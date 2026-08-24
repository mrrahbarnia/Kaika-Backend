from typing import Literal

from pydantic_settings import BaseSettings


class OTP(BaseSettings):
    SECRET_KEY: str
    CODE_LENGTH: int
    TTL_SECONDS: int
    MAX_VERIFY_ATTEMPTS: int
    RESEND_COOLDOWN_SECONDS: int
    MAX_RESENDS_PER_WINDOW: int
    RESEND_WINDOW_SECONDS: int
    CHALLENGE_COOKIE_SECURE: bool = True
    CHALLENGE_COOKIE_SAME_SITE: Literal["lax", "strict", "none"]
