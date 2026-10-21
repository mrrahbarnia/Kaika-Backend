# [v2] from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, Field

from .... import domain

# [v2] Rest & Recovery for streak - disabled for MVP
# TehranCalendarDate = Annotated[
#     date,
#     Field(description="Gregorian calendar date interpreted in Asia/Tehran."),
# ]
# UtcDeadline = Annotated[
#     datetime,
#     Field(description="Timezone-aware UTC deadline."),
# ]


class LevelOut(BaseModel):
    level: int
    required_xp: int


class AchievementLevelOut(BaseModel):
    level: int
    required_progress: int
    reward_xp: int
    reward_frozen_days: int


class AchievementFamilyOut(BaseModel):
    code: domain.AchievementCode
    progress: int
    current: AchievementLevelOut | None
    next: AchievementLevelOut | None


# [v2] Rest & Recovery for streak - disabled for MVP
# class RestOut(BaseModel):
#     rest_id: domain.RestId
#     start_date: TehranCalendarDate
#     end_date: TehranCalendarDate
#     status: domain.RestStatus
#
#
# class RecoveryOut(BaseModel):
#     challenge_id: domain.RecoveryChallengeId
#     code: domain.RecoveryChallengeCode
#     status: domain.RecoveryStatus
#     recoverable_streak: int
#     progress: int
#     required_sessions: int
#     acceptance_deadline: UtcDeadline
#     completion_deadline: UtcDeadline | None


class ProfileOut(BaseModel):
    user_id: domain.UserId
    xp: int
    level: int
    next_level: LevelOut | None
    streak_days: int
    frozen_days: int
    # [v2] Rest & Recovery for streak - disabled for MVP
    # rest: RestOut | None
    # recovery: RecoveryOut | None
    achievements: tuple[AchievementFamilyOut, ...]


class XPProgressOut(BaseModel):
    current_xp: int
    current_level: Annotated[
        int,
        Field(description="The user's current gamification level."),
    ]
    next_level: Annotated[
        int | None,
        Field(
            description=(
                "The next configured gamification level; null at the highest "
                "defined level."
            )
        ),
    ]
    required_xp_for_next_level: Annotated[
        int | None,
        Field(
            description=(
                "Cumulative XP threshold for the next level; null at the highest "
                "defined level."
            )
        ),
    ]


# [v2] Rest & Recovery for streak - disabled for MVP
# class BookRestIn(BaseModel):
#     start_date: TehranCalendarDate
#     end_date: TehranCalendarDate
#
#
# class BookRestOut(BaseModel):
#     rest_id: domain.RestId
