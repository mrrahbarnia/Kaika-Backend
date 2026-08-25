from dataclasses import dataclass

from .. import domain


@dataclass(frozen=True, kw_only=True)
class RegisterCommand:
    first_name: str
    last_name: str
    phone_number: str
    password: str
    role: domain.PlatformRole
    referral_code: str | None


@dataclass(frozen=True)
class RegisterResult:
    user_id: domain.UserId
    challenge_id: domain.OtpChallengeId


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
