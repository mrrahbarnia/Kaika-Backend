from pydantic import Field
from pydantic_settings import BaseSettings


class Taxonomy(BaseSettings):
    CACHE_TTL_SECONDS: int = Field(default=300, ge=1)
