from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from .... import domain


class LeaderboardEntryOut(BaseModel):
    rank: int
    user_id: domain.UserId
    score: Annotated[
        int,
        Field(description="Value interpreted using the response's score_unit field."),
    ]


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
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque cursor for the next page; null when this is the last page."
        ),
    ]
    previous_period_top: PreviousPeriodTopOut
