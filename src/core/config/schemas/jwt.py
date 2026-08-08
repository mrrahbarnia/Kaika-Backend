from typing import Literal

from pydantic_settings import BaseSettings


class JWT(BaseSettings):
    SECRET_KEY: str
    ALGORITHM: str
    REFRESH_TOKEN_SECURE: bool
    REFRESH_TOKEN_SAME_SITE: Literal["lax", "strict", "none"]
    ACCESS_TOKEN_EXPIRES_MINUTE: int
    REFRESH_TOKEN_EXPIRES_DAY: int
