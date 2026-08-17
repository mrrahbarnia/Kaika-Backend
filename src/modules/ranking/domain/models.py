from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto

from . import errors, types


class LeaderboardKind(StrEnum):
    OVERALL_STUDY_TIME = auto()


class LeaderboardPeriod(StrEnum):
    WEEKLY = auto()
    MONTHLY = auto()
    YEARLY = auto()


class RankingRoomStatus(StrEnum):
    ACTIVE = auto()
    ARCHIVED = auto()
    SOFT_DELETED = auto()


class RankingMembershipStatus(StrEnum):
    ACTIVE = auto()
    LEFT = auto()


@dataclass(frozen=True, kw_only=True)
class PeriodWindow:
    period: LeaderboardPeriod
    starts_at: datetime
    ends_at: datetime

    def __post_init__(self) -> None:
        _validate_utc(self.starts_at)
        _validate_utc(self.ends_at)
        if self.ends_at <= self.starts_at:
            raise errors.InvalidRankingTimestamp("period end must follow its start")


@dataclass(frozen=True, kw_only=True)
class StudyContribution:
    session_id: types.SessionId
    started_at: datetime
    completed_at: datetime

    def __post_init__(self) -> None:
        _validate_utc(self.started_at)
        _validate_utc(self.completed_at)
        if self.completed_at < self.started_at:
            raise errors.InvalidRankingTimestamp(
                "session completion cannot precede its start"
            )


@dataclass(frozen=True, kw_only=True)
class UserScore:
    user_id: types.UserId
    study_time_seconds: int

    def __post_init__(self) -> None:
        if self.study_time_seconds < 0:
            raise ValueError("study time cannot be negative")


@dataclass(frozen=True, kw_only=True)
class RankedUserScore(UserScore):
    rank: int

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.rank < 1:
            raise ValueError("rank must be positive")


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise errors.InvalidRankingTimestamp(
            "ranking timestamps must be timezone-aware UTC"
        )
