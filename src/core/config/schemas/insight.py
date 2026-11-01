import json
from contextlib import suppress

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class Insight(BaseSettings):
    BATCH_SIZE: int = Field(gt=0)
    LEASE_SECONDS: float = Field(gt=0)
    MAX_CONCURRENCY: int = Field(gt=0)
    POLL_INTERVAL_SECONDS: float = Field(gt=0)
    DEFAULT_LLM_PROVIDER: str = Field(default="openai")
    DEFAULT_LLM_MODEL: str = Field(default="gpt-4o-mini")
    OPENAI_MODEL: str = Field(default="gpt-4o-mini")
    GEMINI_MODEL: str = Field(default="gemini-1.5-flash")
    ANTHROPIC_MODEL: str = Field(default="claude-3-5-sonnet-latest")
    LLM_API_KEYS: list[str]

    @field_validator("LLM_API_KEYS", mode="before")
    @classmethod
    def parse_api_keys(cls, v: object) -> list[str]:
        if isinstance(v, str):
            text = v.strip()
            if text.startswith("[") and text.endswith("]"):
                with suppress(json.JSONDecodeError, ValueError, TypeError):
                    data: object = json.loads(text)
                    if isinstance(data, list):
                        json_result: list[str] = []
                        data_items: list[object] = data
                        for item in data_items:
                            cleaned = str(item).strip()
                            if cleaned:
                                json_result.append(cleaned)
                        return json_result
            return [k.strip() for k in text.split(",") if k.strip()]

        if isinstance(v, list):
            list_result: list[str] = []
            v_items: list[object] = v
            for item in v_items:
                cleaned = str(item).strip()
                if cleaned:
                    list_result.append(cleaned)
            return list_result

        return []
