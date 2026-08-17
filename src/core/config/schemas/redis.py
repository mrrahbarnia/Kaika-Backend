from pydantic import Field
from pydantic_settings import BaseSettings


class Redis(BaseSettings):
    HOST: str = "redis"
    PORT: int = Field(default=6379, ge=1, le=65535)
    DATABASE: int = Field(default=0, ge=0)
    PASSWORD: str | None = None

    @property
    def get_url(self) -> str:
        credentials = f":{self.PASSWORD}@" if self.PASSWORD else ""
        return f"redis://{credentials}{self.HOST}:{self.PORT}/{self.DATABASE}"
