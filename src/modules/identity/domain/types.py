from enum import StrEnum, auto
from typing import NewType
from uuid import UUID

UserId = NewType("UserId", UUID)
OtpChallengeId = NewType("OtpChallengeId", UUID)
CurriculumId = NewType("CurriculumId", UUID)


class PlatformRole(StrEnum):
    USER = auto()
    COUNSELOR = auto()
    ADMIN = auto()

