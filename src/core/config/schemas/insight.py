import json
from contextlib import suppress
from typing import Self, cast

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings


class Insight(BaseSettings):
    BATCH_SIZE: int = Field(gt=0)
    LEASE_SECONDS: float = Field(gt=0)
    MAX_CONCURRENCY: int = Field(gt=0)
    POLL_INTERVAL_SECONDS: float = Field(gt=0)

    LLM_PROVIDER: str = Field(default="openai")
    LLM_MODEL: str = Field(default="gpt-4o-mini")
    LLM_BASE_URL: str | None = Field(default=None)
    LLM_API_KEY: str | None = Field(default=None)
    LLM_API_KEYS: list[str] = Field(default_factory=list)

    @field_validator("LLM_BASE_URL")
    @classmethod
    def clean_base_url(cls, v: str | None) -> str | None:
        if v and v.strip():
            return v.strip()
        return None

    @field_validator("LLM_API_KEYS", mode="before")
    @classmethod
    def parse_api_keys(cls, v: object) -> list[str]:
        if isinstance(v, str):
            text = v.strip()
            if text.startswith("[") and text.endswith("]"):
                with suppress(json.JSONDecodeError, ValueError, TypeError):
                    data: object = json.loads(text)
                    if isinstance(data, list):
                        items = cast(list[object], data)
                        return [
                            cleaned
                            for item in items
                            if (cleaned := str(item).strip())
                        ]
            return [k.strip() for k in text.split(",") if k.strip()]

        if isinstance(v, list):
            items = cast(list[object], v)
            return [
                cleaned
                for item in items
                if (cleaned := str(item).strip())
            ]

        return []

    @model_validator(mode="after")
    def resolve_api_keys(self) -> Self:
        api_key = self.LLM_API_KEY
        if not self.LLM_API_KEYS and api_key and api_key.strip():
            object.__setattr__(self, "LLM_API_KEYS", [api_key.strip()])
        return self
