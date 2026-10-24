from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, Field

from .... import domain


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


class ProgressOut(BaseModel):
    """User gamification progression view.

    Role-specific field availability:
    - Common: current_level, current_xp, next_level, required_xp_for_next_level
    - Students only: current_streak_days, longest_streak_days, remained_frozen_days, total_study_minutes (null for counselors)
    - Counselors only: current_student_count, peak_student_count, registered_at (null for students)
    """

    current_level: Annotated[
        int,
        Field(description="The user's current gamification level (starts at 1)."),
    ]
    current_xp: Annotated[
        int,
        Field(
            description=(
                "The user's current accumulated public XP (half-XP units rounded up)."
            )
        ),
    ]
    next_level: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "The next gamification level to achieve. Returns null when the user "
                "has achieved the highest defined level."
            ),
        ),
    ]
    required_xp_for_next_level: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "The cumulative public XP threshold required to reach next_level. "
                "Returns null when the user has achieved the highest defined level."
            ),
        ),
    ]
    current_streak_days: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "STUDENT ONLY: The number of active consecutive days in the student's "
                "current streak. Returns null for counselors."
            ),
        ),
    ]
    longest_streak_days: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "STUDENT ONLY: The all-time record for the highest number of consecutive "
                "streak days ever achieved by the student. Returns null for counselors."
            ),
        ),
    ]
    remained_frozen_days: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "STUDENT ONLY: The number of available frozen days remaining to protect "
                "the student's streak on missed days. Returns null for counselors."
            ),
        ),
    ]
    total_study_minutes: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "STUDENT ONLY: The cumulative total study time in minutes. "
                "Returns null for counselors."
            ),
        ),
    ]
    current_student_count: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "COUNSELOR ONLY: The current number of active students assigned to this "
                "counselor. Returns null for students."
            ),
        ),
    ]
    peak_student_count: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "COUNSELOR ONLY: The counselor's all-time record for highest concurrent active "
                "student count. Returns null for students."
            ),
        ),
    ]
    registered_at: Annotated[
        datetime | None,
        Field(
            default=None,
            description=(
                "COUNSELOR ONLY: The date and time when the counselor registered in UTC. "
                "Returns null for students."
            ),
        ),
    ]


class UserProgressOut(ProgressOut):
    """Target user gamification progression view including user platform role."""

    role: Annotated[
        domain.GamificationRole,
        Field(
            description=(
                "The platform role of the target user ('student' or 'counselor'). "
                "Determines which role-specific progression fields are populated."
            )
        ),
    ]


class StreakDayItemOut(BaseModel):
    date: date
    status: domain.StreakDateStatus


class StreakDaysOut(BaseModel):
    days: list[StreakDayItemOut]


class AchievementsOut(BaseModel):
    achievements: list[AchievementFamilyOut]


class UserAchievementsOut(AchievementsOut):
    role: domain.GamificationRole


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
