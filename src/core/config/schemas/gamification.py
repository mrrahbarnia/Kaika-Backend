from decimal import Decimal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class Gamification(BaseSettings):
    DAILY_STUDY_MINUTES: int
    XP_PER_MINUTE: Decimal
    # Maximum number of minutes from one Study session that can award XP. With 240, a ten-hour session grants at most four hours of XP. This cap applies only to XP; the full duration is still allocated to daily study activity, and recovery qualification uses the actual completed duration.
    MAX_XP_SESSION_MINUTES: int
    MAX_FROZEN_DAYS: int
    # Delay after Tehran midnight before the previous streak day becomes final. With 15, the previous day is finalized at 00:15 Tehran. Events delivered afterward can still grant XP but cannot change that day’s streak, frozen-day, rest, recovery, or achievement decisions.
    FINALIZATION_GRACE_MINUTES: int
    REST_MAX_DAYS: int
    # Minimum notice required before a planned rest begins.The Tehran midnight starting the requested rest date must be at least 24 hours after the booking time.
    REST_LEAD_HOURS: int
    REST_COOLDOWN_DAYS: int
    # Minute after Tehran midnight when daily maintenance runs.
    SCHEDULER_MINUTE: int = Field(ge=0, le=59)
    MAINTENANCE_BATCH_SIZE: int = Field(gt=0)
    EXAM_ANALYSIS_XP: int = 50

    @field_validator("XP_PER_MINUTE")
    @classmethod
    def validate_half_xp_precision(cls, value: Decimal) -> Decimal:
        if value * 2 != (value * 2).to_integral_value():
            raise ValueError("XP_PER_MINUTE must use whole or half-XP precision")
        return value

    @property
    def xp_half_units_per_minute(self) -> int:
        return int(self.XP_PER_MINUTE * 2)
