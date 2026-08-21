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
    REDIS: schemas.Redis = schemas.Redis()
    OTP: schemas.OTP = schemas.OTP()
    EVENTS: schemas.Events = schemas.Events()
    GAMIFICATION: schemas.Gamification = schemas.Gamification()
    TAXONOMY: schemas.Taxonomy = schemas.Taxonomy()
    COURSE: schemas.Course = schemas.Course()


ENVS = _ENVS()  # type: ignore
