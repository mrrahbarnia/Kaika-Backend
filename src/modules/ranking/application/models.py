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
class PreviousPeriodTopView:
    period_start: datetime
    period_end: datetime
    items: tuple[LeaderboardEntryView, ...]


@dataclass(frozen=True)
class LeaderboardPageView:
    timezone: str
    score_unit: domain.LeaderboardScoreUnit
    period_start: datetime
    period_end: datetime
    calculated_at: datetime
    items: tuple[LeaderboardEntryView, ...]
    current_user_context: CurrentUserContextView | None
    previous_period_top: PreviousPeriodTopView
