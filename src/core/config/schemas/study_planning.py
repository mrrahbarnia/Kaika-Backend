from pydantic import Field
from pydantic_settings import BaseSettings


class StudyPlanning(BaseSettings):
    MAX_FAVORITE_PLANS: int = Field(default=20, gt=0)
