from datetime import datetime

from pydantic import BaseModel

from .... import domain


class LeaderboardEntryOut(BaseModel):
    rank: int
    user_id: domain.UserId
    score: int


class PreviousPeriodTopOut(BaseModel):
    period_start: datetime
    period_end: datetime
    items: tuple[LeaderboardEntryOut, ...]


class LeaderboardPageOut(BaseModel):
    leaderboard: domain.LeaderboardKind
    period: domain.LeaderboardPeriod
    timezone: str
    score_unit: domain.LeaderboardScoreUnit
    period_start: datetime
    period_end: datetime
    calculated_at: datetime
    items: tuple[LeaderboardEntryOut, ...]
    next_cursor: str | None
    previous_period_top: PreviousPeriodTopOut
