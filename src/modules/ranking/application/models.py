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
    study_time_seconds: int


@dataclass(frozen=True)
class LeaderboardPageView:
    leaderboard: domain.LeaderboardKind
    period: domain.LeaderboardPeriod
    timezone: str
    period_start: datetime
    period_end: datetime
    calculated_at: datetime
    items: tuple[LeaderboardEntryView, ...]
    next_cursor: str | None
