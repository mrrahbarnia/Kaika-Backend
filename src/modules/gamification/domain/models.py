from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum, auto

from .catalog import AchievementCode, RecoveryChallengeCode
from .types import RecoveryChallengeId, RestId


class RestStatus(StrEnum):
    SCHEDULED = auto()
    ACTIVE = auto()
    COMPLETED = auto()


@dataclass(frozen=True, kw_only=True)
class PlannedRest:
    rest_id: RestId
    start_date: date
    end_date: date
    status: RestStatus
    created_at: datetime


class RecoveryStatus(StrEnum):
    OFFERED = auto()
    ACTIVE = auto()
    COMPLETED = auto()
    EXPIRED = auto()


@dataclass(frozen=True, kw_only=True)
class RecoveryChallenge:
    challenge_id: RecoveryChallengeId
    code: RecoveryChallengeCode
    status: RecoveryStatus
    recoverable_streak: int
    offered_at: datetime
    acceptance_deadline: datetime
    accepted_at: datetime | None = None
    completion_deadline: datetime | None = None
    completed_at: datetime | None = None
    progress: int = 0


@dataclass(frozen=True, kw_only=True)
class EarnedAchievement:
    code: AchievementCode
    level: int
    earned_at: datetime
