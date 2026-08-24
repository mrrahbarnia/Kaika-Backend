from datetime import date, datetime

from pydantic import BaseModel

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


class RestOut(BaseModel):
    rest_id: domain.RestId
    start_date: date
    end_date: date
    status: domain.RestStatus


class RecoveryOut(BaseModel):
    challenge_id: domain.RecoveryChallengeId
    code: domain.RecoveryChallengeCode
    status: domain.RecoveryStatus
    recoverable_streak: int
    progress: int
    required_sessions: int
    acceptance_deadline: datetime
    completion_deadline: datetime | None


class ProfileOut(BaseModel):
    user_id: domain.UserId
    xp: int
    level: int
    next_level: LevelOut | None
    streak_days: int
    frozen_days: int
    rest: RestOut | None
    recovery: RecoveryOut | None
    achievements: tuple[AchievementFamilyOut, ...]


class BookRestIn(BaseModel):
    start_date: date
    end_date: date


class BookRestOut(BaseModel):
    rest_id: domain.RestId
