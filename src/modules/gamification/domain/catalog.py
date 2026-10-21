from dataclasses import dataclass
from enum import StrEnum, auto

from .types import GamificationRole


@dataclass(frozen=True, kw_only=True)
class LevelDefinition:
    level: int
    required_xp: int


STUDENT_LEVELS: tuple[LevelDefinition, ...] = (
    LevelDefinition(level=1, required_xp=0),
    LevelDefinition(level=2, required_xp=50),
    LevelDefinition(level=3, required_xp=100),
    LevelDefinition(level=4, required_xp=300),
    LevelDefinition(level=5, required_xp=600),
)

COUNSELOR_LEVELS: tuple[LevelDefinition, ...] = (
    LevelDefinition(level=1, required_xp=0),
    LevelDefinition(level=2, required_xp=25),
    LevelDefinition(level=3, required_xp=50),
    LevelDefinition(level=4, required_xp=150),
    LevelDefinition(level=5, required_xp=300),
)

LEVELS: tuple[LevelDefinition, ...] = STUDENT_LEVELS


def get_levels(role: GamificationRole) -> tuple[LevelDefinition, ...]:
    if role is GamificationRole.COUNSELOR:
        return COUNSELOR_LEVELS
    return STUDENT_LEVELS


class AchievementCode(StrEnum):
    CONSISTENCY = auto()
    REFERRALS = auto()
    STUDENTS = auto()


@dataclass(frozen=True, kw_only=True)
class AchievementDefinition:
    role: GamificationRole
    code: AchievementCode
    level: int
    required_progress: int
    reward_xp: int
    reward_frozen_days: int = 0
    enabled: bool = True

    def __post_init__(self) -> None:
        if (self.level < 1) or (self.required_progress < 1):
            raise ValueError("achievement level and progress must be positive")

        if (self.reward_xp < 0) or (self.reward_frozen_days < 0):
            raise ValueError("achievement rewards cannot be negative")


INITIAL_ACHIEVEMENT_DEFINITIONS: tuple[AchievementDefinition, ...] = (
    AchievementDefinition(
        role=GamificationRole.STUDENT,
        code=AchievementCode.CONSISTENCY,
        level=1,
        required_progress=7,
        reward_xp=100,
    ),
    AchievementDefinition(
        role=GamificationRole.STUDENT,
        code=AchievementCode.CONSISTENCY,
        level=2,
        required_progress=30,
        reward_xp=200,
    ),
    AchievementDefinition(
        role=GamificationRole.STUDENT,
        code=AchievementCode.CONSISTENCY,
        level=3,
        required_progress=100,
        reward_xp=300,
        reward_frozen_days=1,
    ),
    AchievementDefinition(
        role=GamificationRole.STUDENT,
        code=AchievementCode.REFERRALS,
        level=1,
        required_progress=1,
        reward_xp=50,
    ),
    AchievementDefinition(
        role=GamificationRole.STUDENT,
        code=AchievementCode.REFERRALS,
        level=2,
        required_progress=5,
        reward_xp=150,
    ),
    AchievementDefinition(
        role=GamificationRole.STUDENT,
        code=AchievementCode.REFERRALS,
        level=3,
        required_progress=10,
        reward_xp=300,
    ),
    AchievementDefinition(
        role=GamificationRole.COUNSELOR,
        code=AchievementCode.REFERRALS,
        level=1,
        required_progress=1,
        reward_xp=50,
    ),
    AchievementDefinition(
        role=GamificationRole.COUNSELOR,
        code=AchievementCode.REFERRALS,
        level=2,
        required_progress=5,
        reward_xp=150,
    ),
    AchievementDefinition(
        role=GamificationRole.COUNSELOR,
        code=AchievementCode.REFERRALS,
        level=3,
        required_progress=10,
        reward_xp=300,
    ),
    AchievementDefinition(
        role=GamificationRole.COUNSELOR,
        code=AchievementCode.STUDENTS,
        level=1,
        required_progress=1,
        reward_xp=50,
    ),
    AchievementDefinition(
        role=GamificationRole.COUNSELOR,
        code=AchievementCode.STUDENTS,
        level=2,
        required_progress=5,
        reward_xp=150,
    ),
    AchievementDefinition(
        role=GamificationRole.COUNSELOR,
        code=AchievementCode.STUDENTS,
        level=3,
        required_progress=10,
        reward_xp=300,
    ),
)


# [v2] Rest & Recovery for streak - disabled for MVP
# class RecoveryChallengeCode(StrEnum):
#     THREE_TWO_HOUR_SESSIONS = auto()
#
#
# RECOVERY_REQUIRED_SESSIONS = 3
# RECOVERY_MINIMUM_SESSION_MINUTES = 120
