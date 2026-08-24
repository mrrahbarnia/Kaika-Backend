from pydantic_settings import BaseSettings


class Taxonomy(BaseSettings):
    CACHE_TTL_SECONDS: int
