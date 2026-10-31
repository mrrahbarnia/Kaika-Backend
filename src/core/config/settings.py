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
    REDIS: schemas.Redis
    OTP: schemas.OTP
    EVENTS: schemas.Events
    GAMIFICATION: schemas.Gamification
    STUDY: schemas.Study
    STUDY_PLANNING: schemas.StudyPlanning = schemas.StudyPlanning()
    NOTIFICATIONS: schemas.Notifications = schemas.Notifications()
    COUNSELOR_RELATIONS: schemas.CounselorRelations = schemas.CounselorRelations()
    IDENTITY: schemas.Identity = schemas.Identity()
    INSIGHT: schemas.Insight
    # COURSE: schemas.Course


ENVS = _ENVS()  # type: ignore
