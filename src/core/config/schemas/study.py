from pydantic import Field
from pydantic_settings import BaseSettings


class Study(BaseSettings):
    MAX_OPEN_SESSION_MINUTES: int = Field(gt=0)
    TIMER_GRACE_MINUTES: int = Field(ge=0)
    MAX_TIMER_MINUTES: int = Field(gt=0)
