from decimal import Decimal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class Gamification(BaseSettings):
    DAILY_STUDY_MINUTES: int = Field(default=20, ge=1)
    XP_PER_MINUTE: Decimal = Field(default=Decimal("0.5"), gt=0)
    MAX_XP_SESSION_MINUTES: int = Field(default=240, ge=1)
    MAX_FROZEN_DAYS: int = Field(default=2, ge=0)
    FINALIZATION_GRACE_MINUTES: int = Field(default=15, ge=0, le=59)
    REST_MAX_DAYS: int = Field(default=7, ge=1)
    REST_LEAD_HOURS: int = Field(default=24, ge=0)
    REST_COOLDOWN_DAYS: int = Field(default=90, ge=0)
    SCHEDULER_MINUTE: int = Field(default=15, ge=0, le=59)
    MAINTENANCE_BATCH_SIZE: int = Field(default=100, ge=1)

    @field_validator("XP_PER_MINUTE")
    @classmethod
    def validate_half_xp_precision(cls, value: Decimal) -> Decimal:
        if value * 2 != (value * 2).to_integral_value():
            raise ValueError("XP_PER_MINUTE must use whole or half-XP precision")
        return value

    @property
    def xp_half_units_per_minute(self) -> int:
        return int(self.XP_PER_MINUTE * 2)
