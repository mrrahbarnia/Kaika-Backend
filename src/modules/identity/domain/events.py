from dataclasses import dataclass

from src.shared.const import DomainEvent

from .types import OtpChallengeId, UserId


@dataclass(frozen=True, kw_only=True)
class UserRegistered(DomainEvent):
    user_id: UserId
    challenge_id: OtpChallengeId


@dataclass(frozen=True, kw_only=True)
class UserActivated(DomainEvent):
    user_id: UserId


@dataclass(frozen=True, kw_only=True)
class InvitedUserActivated(DomainEvent):
    inviter_user_id: UserId
    invitee_user_id: UserId


@dataclass(frozen=True, kw_only=True)
class UserOTPResendRequested(DomainEvent):
    user_id: UserId
    challenge_id: OtpChallengeId


@dataclass(frozen=True, kw_only=True)
class RegistrationStarted(DomainEvent):
    user_id: UserId
    challenge_id: OtpChallengeId


@dataclass(frozen=True, kw_only=True)
class RegistrationOTPRequested(DomainEvent):
    user_id: UserId
    challenge_id: OtpChallengeId
