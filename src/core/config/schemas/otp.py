from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings


class OTP(BaseSettings):
    SECRET_KEY: str = "development-only-change-me"
    CODE_LENGTH: int = Field(default=6, ge=4, le=10)
    TTL_SECONDS: int = Field(default=300, ge=30)
    MAX_VERIFY_ATTEMPTS: int = Field(default=5, ge=1)
    RESEND_COOLDOWN_SECONDS: int = Field(default=60, ge=1)
    MAX_RESENDS_PER_WINDOW: int = Field(default=3, ge=1)
    RESEND_WINDOW_SECONDS: int = Field(default=3600, ge=60)
    CHALLENGE_COOKIE_SECURE: bool = True
    CHALLENGE_COOKIE_SAME_SITE: Literal["lax", "strict", "none"] = "lax"
