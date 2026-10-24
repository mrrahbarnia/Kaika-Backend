from dataclasses import dataclass
from datetime import date, datetime

from .. import domain


@dataclass(frozen=True, kw_only=True)
class LevelView:
    level: int
    required_xp: int


@dataclass(frozen=True, kw_only=True)
class AchievementLevelView:
    level: int
    required_progress: int
    reward_xp: int
    reward_frozen_days: int


@dataclass(frozen=True, kw_only=True)
class AchievementFamilyView:
    code: domain.AchievementCode
    progress: int
    current: AchievementLevelView | None
    next: AchievementLevelView | None


@dataclass(frozen=True, kw_only=True)
class UserGamificationProgressView:
    current_level: int
    current_xp: int
    next_level: int | None
    required_xp_for_next_level: int | None
    current_streak_days: int | None
    longest_streak_days: int | None
    remained_frozen_days: int | None
    current_student_count: int | None = None
    peak_student_count: int | None = None
    role: domain.GamificationRole | None = None
    total_study_minutes: int | None = None
    registered_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class StreakDayStatusItemView:
    date: date
    status: domain.StreakDateStatus


@dataclass(frozen=True, kw_only=True)
class UserStreakDaysView:
    days: tuple[StreakDayStatusItemView, ...]


@dataclass(frozen=True, kw_only=True)
class UserAchievementsView:
    achievements: tuple[AchievementFamilyView, ...]
    role: domain.GamificationRole | None = None


# [v2] Rest & Recovery for streak - disabled for MVP
# @dataclass(frozen=True, kw_only=True)
# class RestView:
#     rest_id: domain.RestId
#     start_date: date
#     end_date: date
#     status: domain.RestStatus
#
#
# @dataclass(frozen=True, kw_only=True)
# class RecoveryView:
#     challenge_id: domain.RecoveryChallengeId
#     code: domain.RecoveryChallengeCode
#     status: domain.RecoveryStatus
#     recoverable_streak: int
#     progress: int
#     required_sessions: int
#     acceptance_deadline: datetime
#     completion_deadline: datetime | None


@dataclass(frozen=True, kw_only=True)
class ProfileView:
    user_id: domain.UserId
    xp: int
    level: int
    next_level: LevelView | None
    streak_days: int
    frozen_days: int
    # [v2] Rest & Recovery for streak - disabled for MVP
    # rest: RestView | None
    # recovery: RecoveryView | None
    achievements: tuple[AchievementFamilyView, ...]


@dataclass(frozen=True, kw_only=True)
class XPProgressView:
    current_xp: int
    current_level: int
    next_level: int | None
    required_xp_for_next_level: int | None
