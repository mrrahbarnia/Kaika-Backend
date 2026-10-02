from typing import NewType
from uuid import UUID

UserId = NewType("UserId", UUID)
OtpChallengeId = NewType("OtpChallengeId", UUID)
CurriculumId = NewType("CurriculumId", UUID)
