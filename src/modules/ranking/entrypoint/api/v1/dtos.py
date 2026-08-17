from datetime import datetime

from pydantic import BaseModel

from .... import domain


class LeaderboardEntryOut(BaseModel):
    rank: int
    user_id: domain.UserId
    study_time_seconds: int


class LeaderboardPageOut(BaseModel):
    leaderboard: domain.LeaderboardKind
    period: domain.LeaderboardPeriod
    timezone: str
    period_start: datetime
    period_end: datetime
    calculated_at: datetime
    items: tuple[LeaderboardEntryOut, ...]
    next_cursor: str | None
