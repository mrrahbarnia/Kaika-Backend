from pydantic import Field
from pydantic_settings import BaseSettings


class Identity(BaseSettings):
    LOOKUP_RATE_LIMIT_REQUESTS: int = Field(default=5, gt=0)
    LOOKUP_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, gt=0)

