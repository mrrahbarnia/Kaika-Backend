from pydantic_settings import BaseSettings, SettingsConfigDict

from src.shared.const import Environment

from . import schemas


class _ENVS(BaseSettings):
    model_config = SettingsConfigDict(
        env_nested_delimiter="__",
        env_file=".env",
    )
    ENVIRONMENT: Environment
    POSTGRESQL: schemas.PostgreSQL
    FASTAPI: schemas.FastAPI
    VALIDATION: schemas.Validation
    JWT: schemas.JWT
    EVENTS: schemas.Events = schemas.Events()


ENVS = _ENVS()  # type: ignore
