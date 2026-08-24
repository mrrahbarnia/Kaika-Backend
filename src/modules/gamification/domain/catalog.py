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


class RecoveryChallengeCode(StrEnum):
    THREE_TWO_HOUR_SESSIONS = auto()


RECOVERY_REQUIRED_SESSIONS = 3
RECOVERY_MINIMUM_SESSION_MINUTES = 120
