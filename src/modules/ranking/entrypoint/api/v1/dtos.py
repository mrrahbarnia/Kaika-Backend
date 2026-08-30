from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from .... import domain

TehranOffsetTimestamp = Annotated[
    datetime,
    Field(
        description=(
            "Timezone-aware timestamp serialized with the response timezone's UTC "
            "offset; the timezone is Asia/Tehran in v1."
        )
    ),
]


class LeaderboardEntryOut(BaseModel):
    rank: int
    user_id: domain.UserId
    score: Annotated[
        int,
        Field(description="Value interpreted using the response's score_unit field."),
    ]


class PreviousPeriodTopOut(BaseModel):
    period_start: TehranOffsetTimestamp
    period_end: TehranOffsetTimestamp
    items: tuple[LeaderboardEntryOut, ...]


class LeaderboardPageOut(BaseModel):
    leaderboard: domain.LeaderboardKind
    period: domain.LeaderboardPeriod
    timezone: Annotated[
        str,
        Field(
            description=(
                "IANA timezone used by all period and calculation timestamps in "
                "this response; currently Asia/Tehran."
            )
        ),
    ]
    score_unit: domain.LeaderboardScoreUnit
    period_start: TehranOffsetTimestamp
    period_end: TehranOffsetTimestamp
    calculated_at: TehranOffsetTimestamp
    items: tuple[LeaderboardEntryOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque cursor for the next page; null when this is the last page."
        ),
    ]
    previous_period_top: PreviousPeriodTopOut
