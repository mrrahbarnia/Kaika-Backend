from dataclasses import dataclass
from enum import StrEnum, auto

from .. import domain


class RegistrationNextAction(StrEnum):
    VERIFY_PHONE = auto()
    COMPLETE_PROFILE = auto()


@dataclass(frozen=True, kw_only=True)
class StartRegistrationCommand:
    phone_number: str
    password: str


@dataclass(frozen=True)
class RegistrationProgress:
    next_action: RegistrationNextAction
    user_id: domain.UserId
    challenge_id: domain.OtpChallengeId | None = None
    registration_token: str | None = None
    password_updated: bool = False


@dataclass(frozen=True, kw_only=True)
class CompleteRegistrationCommand:
    registration_token: str
    avatar: str
    first_name: str
    last_name: str
    role: domain.PlatformRole
    curriculum_id: domain.CurriculumId | None
    referral_code: str | None


@dataclass(frozen=True)
class RegistrationCompletionResult:
    user_id: domain.UserId
    tokens: "TokenPair"


@dataclass(frozen=True, kw_only=True)
class LoginCommand:
    phone_number: str
    password: str


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str


@dataclass(frozen=True)
class TokenIdentity:
    user_id: domain.UserId
    role: domain.PlatformRole


@dataclass(frozen=True)
class InvitationSummary:
    invitation_code: domain.InvitationCode
    activated_invite_count: int


@dataclass(frozen=True)
class StudentProfile:
    user_id: domain.UserId
    first_name: str
    last_name: str


@dataclass(frozen=True)
class UserProfile:
    user_id: domain.UserId
    avatar: str
    full_name: str


@dataclass(frozen=True)
class CurriculumSelection:
    curriculum_id: domain.CurriculumId


@dataclass(frozen=True, kw_only=True)
class ChangeCurriculumCommand:
    actor: TokenIdentity
    curriculum_id: domain.CurriculumId
