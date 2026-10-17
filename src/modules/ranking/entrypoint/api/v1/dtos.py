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
        Field(
            description=(
                "Value interpreted using the response's score_unit field. Progression "
                "scores are signed whole percentages from -100 through 100."
            )
        ),
    ]


class PreviousWeekTopOut(BaseModel):
    week_start: TehranOffsetTimestamp
    week_end: TehranOffsetTimestamp
    items: tuple[LeaderboardEntryOut, ...]


class CurrentUserContextOut(BaseModel):
    upper: LeaderboardEntryOut | None
    current: LeaderboardEntryOut
    lower: LeaderboardEntryOut | None


class LeaderboardPageOut(BaseModel):
    timezone: Annotated[
        str,
        Field(
            description=(
                "IANA timezone used by all week and calculation timestamps in "
                "this response; currently Asia/Tehran."
            )
        ),
    ]
    score_unit: domain.LeaderboardScoreUnit
    week_start: TehranOffsetTimestamp
    week_end: TehranOffsetTimestamp
    calculated_at: TehranOffsetTimestamp
    items: tuple[LeaderboardEntryOut, ...]
    current_user_context: CurrentUserContextOut | None = None
    previous_week_top: PreviousWeekTopOut


class UserProgressionMetricsOut(BaseModel):
    is_eligible: bool
    current_study_time_seconds: int | None = None
    previous_study_time_seconds: int | None = None
    current_consistent_days: int | None = None
    previous_consistent_days: int | None = None
    progression_score: int | None = None
    calculated_at: TehranOffsetTimestamp | None = None
    current_week_start: TehranOffsetTimestamp | None = None
    previous_week_start: TehranOffsetTimestamp | None = None
