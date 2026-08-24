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
    REFERRALS = auto()


@dataclass(frozen=True, kw_only=True)
class AchievementDefinition:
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
        code=AchievementCode.CONSISTENCY,
        level=1,
        required_progress=7,
        reward_xp=100,
    ),
    AchievementDefinition(
        code=AchievementCode.CONSISTENCY,
        level=2,
        required_progress=30,
        reward_xp=200,
    ),
    AchievementDefinition(
        code=AchievementCode.CONSISTENCY,
        level=3,
        required_progress=100,
        reward_xp=300,
        reward_frozen_days=1,
    ),
    AchievementDefinition(
        code=AchievementCode.REFERRALS,
        level=1,
        required_progress=1,
        reward_xp=50,
    ),
    AchievementDefinition(
        code=AchievementCode.REFERRALS,
        level=2,
        required_progress=5,
        reward_xp=150,
    ),
    AchievementDefinition(
        code=AchievementCode.REFERRALS,
        level=3,
        required_progress=10,
        reward_xp=300,
    ),
)


class RecoveryChallengeCode(StrEnum):
    THREE_TWO_HOUR_SESSIONS = auto()


RECOVERY_REQUIRED_SESSIONS = 3
RECOVERY_MINIMUM_SESSION_MINUTES = 120
