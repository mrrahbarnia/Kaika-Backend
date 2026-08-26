from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings


class Notifications(BaseSettings):
    BATCH_SIZE: int = Field(default=100, gt=0, le=1000)
    POLL_INTERVAL_SECONDS: float = Field(default=1.0, gt=0)
    LEASE_SECONDS: float = Field(default=60.0, gt=0)
    MAX_ATTEMPTS: int = Field(default=5, gt=0)
    BASE_DELAY_SECONDS: float = Field(default=1.0, gt=0)
    MAX_DELAY_SECONDS: float = Field(default=60.0, gt=0)

    @model_validator(mode="after")
    def validate_delays(self) -> Self:
        if self.MAX_DELAY_SECONDS < self.BASE_DELAY_SECONDS:
            raise ValueError(
                "NOTIFICATIONS__MAX_DELAY_SECONDS must not be below the base delay"
            )
        return self
