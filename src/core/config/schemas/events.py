from typing import Self

from pydantic import model_validator
from pydantic_settings import BaseSettings


class Events(BaseSettings):
    BATCH_SIZE: int
    POLL_INTERVAL_SECONDS: float
    LEASE_SECONDS: float
    MAX_ATTEMPTS: int
    BASE_DELAY_SECONDS: float
    BACKOFF_MULTIPLIER: float
    MAX_DELAY_SECONDS: float
    JITTER_RATIO: float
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
