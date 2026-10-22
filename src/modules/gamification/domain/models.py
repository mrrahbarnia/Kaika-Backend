from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum, auto

from .catalog import AchievementCode  # RecoveryChallengeCode
from .types import ActivitySourceCode  # RecoveryChallengeId, RestId

# [v2] Rest & Recovery for streak - disabled for MVP
# class RestStatus(StrEnum):
#     SCHEDULED = auto()
#     ACTIVE = auto()
#     COMPLETED = auto()
#
#
# @dataclass(frozen=True, kw_only=True)
# class PlannedRest:
#     rest_id: RestId
#     start_date: date
#     end_date: date
#     status: RestStatus
#     created_at: datetime
#
#
# class RecoveryStatus(StrEnum):
#     OFFERED = auto()
#     ACTIVE = auto()
#     COMPLETED = auto()
#     EXPIRED = auto()


class StreakDayStatus(StrEnum):
    QUALIFIED_PENDING = auto()
    ADVANCED = auto()
    PAUSED = auto()
    FROZEN = auto()
    BROKEN = auto()
    INACTIVE = auto()


class StreakDateStatus(StrEnum):
    COMPLETED = auto()
    FROZEN = auto()
    UNCOMPLETED = auto()
    IN_PROGRESS = auto()
    FUTURE = auto()


@dataclass(frozen=True, kw_only=True)
class StreakDayDecision:
    activity_date: date
    status: StreakDayStatus
    source_code: ActivitySourceCode | None
    source_key: str | None
    qualified_at: datetime | None
    resolved_at: datetime | None
    finalized_at: datetime | None


# [v2] Rest & Recovery for streak - disabled for MVP
# @dataclass(frozen=True, kw_only=True)
# class RecoveryChallenge:
#     challenge_id: RecoveryChallengeId
#     code: RecoveryChallengeCode
#     status: RecoveryStatus
#     recoverable_streak: int
#     offered_at: datetime
#     acceptance_deadline: datetime
#     accepted_at: datetime | None = None
#     completion_deadline: datetime | None = None
#     completed_at: datetime | None = None
#     progress: int = 0


@dataclass(frozen=True, kw_only=True)
class EarnedAchievement:
    code: AchievementCode
    level: int
    earned_at: datetime
