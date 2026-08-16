from dataclasses import dataclass
from random import Random


@dataclass(frozen=True, kw_only=True)
class RetryPolicy:
    max_attempts: int
    base_delay_seconds: float
    backoff_multiplier: float
    max_delay_seconds: float
    jitter_ratio: float

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be positive")

        if self.base_delay_seconds <= 0:
            raise ValueError("base_delay_seconds must be positive")

        if self.backoff_multiplier < 1:
            raise ValueError("backoff_multiplier must be at least one")

        if self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("max_delay_seconds must not be below the base delay")

        if not 0 <= self.jitter_ratio <= 1:
            raise ValueError("jitter_ratio must be between zero and one")

    def delay_seconds(self, *, attempt_count: int, random: Random) -> float:
        if attempt_count < 1:
            raise ValueError("attempt_count must be positive")

        exponential = self.base_delay_seconds * (
            self.backoff_multiplier ** (attempt_count - 1)
        )
        bounded = min(exponential, self.max_delay_seconds)
        jitter = bounded * self.jitter_ratio

        return max(
            0.0,
            min(
                self.max_delay_seconds,
                random.uniform(
                    bounded - jitter,
                    bounded + jitter,
                ),
            ),
        )
