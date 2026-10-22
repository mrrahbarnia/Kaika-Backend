from enum import StrEnum, auto
from typing import NewType
from uuid import UUID

UserId = NewType("UserId", UUID)
SessionId = NewType("SessionId", UUID)
ActivitySourceCode = NewType("ActivitySourceCode", str)
XPTransactionId = NewType("XPTransactionId", UUID)


class GamificationRole(StrEnum):
    STUDENT = auto()
    COUNSELOR = auto()


class XPGrantReason(StrEnum):
    STUDY_SESSION_COMPLETED = auto()
    ACHIEVEMENT_REWARD = auto()
    EXAM_ANALYSIS_COMPLETED = auto()

# [v2] Rest & Recovery for streak - disabled for MVP
# RestId = NewType("RestId", UUID)
# RecoveryChallengeId = NewType("RecoveryChallengeId", UUID)
