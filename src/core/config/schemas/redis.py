from pydantic_settings import BaseSettings


class Redis(BaseSettings):
    HOST: str
    PORT: int
    DATABASE: int
    PASSWORD: str | None = None

    @property
    def get_url(self) -> str:
        credentials = f":{self.PASSWORD}@" if self.PASSWORD else ""
        return f"redis://{credentials}{self.HOST}:{self.PORT}/{self.DATABASE}"
