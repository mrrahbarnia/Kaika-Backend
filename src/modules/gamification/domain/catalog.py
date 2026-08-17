from dataclasses import dataclass
from enum import StrEnum, auto


@dataclass(frozen=True, kw_only=True)
class LevelDefinition:
    level: int
    required_xp: int


LEVELS: tuple[LevelDefinition, ...] = (
    LevelDefinition(level=1, required_xp=0),
    LevelDefinition(level=2, required_xp=100),
    LevelDefinition(level=3, required_xp=300),
    LevelDefinition(level=4, required_xp=600),
    LevelDefinition(level=5, required_xp=1000),
)


class AchievementCode(StrEnum):
    CONSISTENCY = auto()


@dataclass(frozen=True, kw_only=True)
class AchievementDefinition:
    code: AchievementCode
    level: int
    required_streak_days: int
    reward_xp: int
    reward_frozen_days: int = 0


ACHIEVEMENTS: tuple[AchievementDefinition, ...] = (
    AchievementDefinition(
        code=AchievementCode.CONSISTENCY,
        level=1,
        required_streak_days=7,
        reward_xp=100,
    ),
    AchievementDefinition(
        code=AchievementCode.CONSISTENCY,
        level=2,
        required_streak_days=30,
        reward_xp=200,
    ),
    AchievementDefinition(
        code=AchievementCode.CONSISTENCY,
        level=3,
        required_streak_days=100,
        reward_xp=300,
        reward_frozen_days=1,
    ),
)


class RecoveryChallengeCode(StrEnum):
    THREE_TWO_HOUR_SESSIONS = auto()


RECOVERY_REQUIRED_SESSIONS = 3
RECOVERY_MINIMUM_SESSION_MINUTES = 120

