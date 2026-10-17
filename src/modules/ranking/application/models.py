from dataclasses import dataclass
from datetime import datetime

from .. import domain


@dataclass(frozen=True)
class ActorContext:
    user_id: domain.UserId
    is_platform_admin: bool


@dataclass(frozen=True)
class LeaderboardEntryView:
    rank: int
    user_id: domain.UserId
    score: int


@dataclass(frozen=True)
class CurrentUserContextView:
    upper: LeaderboardEntryView | None
    current: LeaderboardEntryView
    lower: LeaderboardEntryView | None


@dataclass(frozen=True)
class PreviousWeekTopView:
    week_start: datetime
    week_end: datetime
    items: tuple[LeaderboardEntryView, ...]


@dataclass(frozen=True)
class LeaderboardPageView:
    timezone: str
    score_unit: domain.LeaderboardScoreUnit
    week_start: datetime
    week_end: datetime
    calculated_at: datetime
    items: tuple[LeaderboardEntryView, ...]
    current_user_context: CurrentUserContextView | None
    previous_week_top: PreviousWeekTopView


@dataclass(frozen=True)
class UserProgressionMetricsView:
    is_eligible: bool
    current_study_time_seconds: int | None = None
    previous_study_time_seconds: int | None = None
    current_consistent_days: int | None = None
    previous_consistent_days: int | None = None
    progression_score: int | None = None
    calculated_at: datetime | None = None
    current_week_start: datetime | None = None
    previous_week_start: datetime | None = None
