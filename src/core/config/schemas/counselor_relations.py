from pydantic import Field
from pydantic_settings import BaseSettings


class CounselorRelations(BaseSettings):
    MAX_PENDING_INVITATIONS: int = Field(default=5, gt=0)
