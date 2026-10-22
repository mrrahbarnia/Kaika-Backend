from dataclasses import dataclass
from datetime import date  # [v2] datetime

from src.shared.const import DomainEvent

from .catalog import AchievementCode  # RecoveryChallengeCode
from .types import UserId, XPGrantReason, XPTransactionId  # RecoveryChallengeId, RestId


@dataclass(frozen=True, kw_only=True)
class XPGranted(DomainEvent):
    transaction_id: XPTransactionId
    user_id: UserId
    amount_half_units: int
    reason: XPGrantReason


@dataclass(frozen=True, kw_only=True)
class UserLeveledUp(DomainEvent):
    user_id: UserId
    previous_level: int
    new_level: int


@dataclass(frozen=True, kw_only=True)
class StreakAdvanced(DomainEvent):
    user_id: UserId
    day: date
    streak_days: int


@dataclass(frozen=True, kw_only=True)
class FrozenDayConsumed(DomainEvent):
    user_id: UserId
    day: date
    remaining_frozen_days: int


@dataclass(frozen=True, kw_only=True)
class FrozenDaysRefilled(DomainEvent):
    user_id: UserId
    frozen_days: int


# [v2] Rest & Recovery for streak - disabled for MVP
# @dataclass(frozen=True, kw_only=True)
# class PlannedRestScheduled(DomainEvent):
#     rest_id: RestId
#     user_id: UserId
#     start_date: date
#     end_date: date
#
#
# @dataclass(frozen=True, kw_only=True)
# class StreakRecoveryOffered(DomainEvent):
#     challenge_id: RecoveryChallengeId
#     user_id: UserId
#     challenge_code: RecoveryChallengeCode
#     recoverable_streak: int
#     acceptance_deadline: datetime
#
#
# @dataclass(frozen=True, kw_only=True)
# class StreakRecoveryAccepted(DomainEvent):
#     challenge_id: RecoveryChallengeId
#     user_id: UserId
#     completion_deadline: datetime
#
#
# @dataclass(frozen=True, kw_only=True)
# class StreakRecovered(DomainEvent):
#     challenge_id: RecoveryChallengeId
#     user_id: UserId
#     restored_streak: int
#
#
# @dataclass(frozen=True, kw_only=True)
# class StreakRecoveryExpired(DomainEvent):
#     challenge_id: RecoveryChallengeId
#     user_id: UserId


@dataclass(frozen=True, kw_only=True)
class AchievementEarned(DomainEvent):
    user_id: UserId
    achievement_code: AchievementCode
    achievement_level: int
