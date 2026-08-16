from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings


class Events(BaseSettings):
    BATCH_SIZE: int = Field(default=50, ge=1)
    POLL_INTERVAL_SECONDS: float = Field(default=0.5, gt=0)
    LEASE_SECONDS: float = Field(default=30.0, gt=0)
    MAX_ATTEMPTS: int = Field(default=8, ge=1)
    BASE_DELAY_SECONDS: float = Field(default=1.0, gt=0)
    BACKOFF_MULTIPLIER: float = Field(default=2.0, ge=1)
    MAX_DELAY_SECONDS: float = Field(default=300.0, gt=0)
    JITTER_RATIO: float = Field(default=0.2, ge=0, le=1)
    WORKER_ID: str | None = (
        None  # If not passed worker has ID f"{socket.gethostname()}:{os.getpid()}:{uuid7()}"
    )

    @model_validator(mode="after")
    def validate_retry_delays(self) -> Self:
        if self.MAX_DELAY_SECONDS < self.BASE_DELAY_SECONDS:
            raise ValueError(
                "EVENTS__MAX_DELAY_SECONDS must not be below the base delay"
            )
        return self
