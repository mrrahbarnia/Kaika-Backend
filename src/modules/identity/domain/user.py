from datetime import datetime
from enum import StrEnum, auto

from src.shared.const import AggregateRoot

from . import errors, events
from .types import OtpChallengeId, UserId
from .value_objects import InvitationCode, PhoneNumber, normalize_name


class PlatformRole(StrEnum):
    ADMIN = auto()
    COUNSELOR = auto()
    USER = auto()


class AccountStatus(StrEnum):
    PENDING_ACTIVATION = auto()
    ACTIVE = auto()


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()

    if (offset is None) or (offset.total_seconds() != 0):
        raise ValueError("identity timestamps must be timezone-aware UTC")


class User(AggregateRoot):
    def __init__(
        self,
        *,
        user_id: UserId,
        challenge_id: OtpChallengeId,
        first_name: str,
        last_name: str,
        phone_number: PhoneNumber,
        password_hash: str,
        role: PlatformRole,
        invitation_code: InvitationCode,
        invited_by_user_id: UserId | None,
        registered_at: datetime,
    ) -> None:
        super().__init__()

        _validate_utc(registered_at)

        if not password_hash:
            raise errors.InvalidUserData("password hash is required")
        if role not in (PlatformRole.USER, PlatformRole.COUNSELOR):
            raise errors.InvalidUserData("role is not available for registration")

        self.user_id = user_id
        self.first_name = normalize_name(first_name, field="first_name")
        self.last_name = normalize_name(last_name, field="last_name")
        self.phone_number = phone_number
        self.password_hash = password_hash
        self.role: PlatformRole = role
        self.invitation_code = invitation_code
        self.invited_by_user_id: UserId | None = invited_by_user_id
        self.status = AccountStatus.PENDING_ACTIVATION
        self.activated_at: datetime | None = None
        self.created_at = registered_at
        self.updated_at = registered_at
        self._record(
            events.UserRegistered(
                user_id=user_id,
                challenge_id=challenge_id,
                occurred_at=registered_at,
            )
        )

    @classmethod
    def rehydrate(
        cls,
        *,
        user_id: UserId,
        first_name: str,
        last_name: str,
        phone_number: PhoneNumber,
        password_hash: str,
        role: PlatformRole,
        invitation_code: InvitationCode,
        invited_by_user_id: UserId | None,
        status: AccountStatus,
        activated_at: datetime | None,
        created_at: datetime,
        updated_at: datetime,
    ) -> "User":
        _validate_utc(created_at)
        _validate_utc(updated_at)

        if updated_at < created_at:
            raise errors.InvalidUserData("updated_at cannot precede created_at")
        if activated_at is not None:
            _validate_utc(activated_at)
        if (status is AccountStatus.ACTIVE) is not (activated_at is not None):
            raise errors.InvalidUserData("account activation state is incomplete")

        if not password_hash:
            raise errors.InvalidUserData("password hash is required")

        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.user_id = user_id
        instance.first_name = normalize_name(first_name, field="first_name")
        instance.last_name = normalize_name(last_name, field="last_name")
        instance.phone_number = phone_number
        instance.password_hash = password_hash
        instance.role = role
        instance.invitation_code = invitation_code
        instance.invited_by_user_id = invited_by_user_id
        instance.status = status
        instance.activated_at = activated_at
        instance.created_at = created_at
        instance.updated_at = updated_at
        return instance

    @property
    def is_active(self) -> bool:
        return self.status is AccountStatus.ACTIVE

    def activate(self, *, at: datetime) -> None:
        _validate_utc(at)

        if at < self.created_at:
            raise errors.InvalidUserData("activation cannot precede registration")

        if self.status is AccountStatus.ACTIVE:
            return

        self.status = AccountStatus.ACTIVE
        self.activated_at = at
        self.updated_at = at
        self._record(events.UserActivated(user_id=self.user_id, occurred_at=at))
        if self.invited_by_user_id is not None:
            self._record(
                events.InvitedUserActivated(
                    inviter_user_id=self.invited_by_user_id,
                    invitee_user_id=self.user_id,
                    occurred_at=at,
                )
            )

    def request_otp_resend(self, *, challenge_id: OtpChallengeId, at: datetime) -> None:
        _validate_utc(at)

        if self.status is not AccountStatus.PENDING_ACTIVATION:
            raise errors.OTPNotAllowed("only pending accounts can request an OTP")

        self._record(
            events.UserOTPResendRequested(
                user_id=self.user_id,
                challenge_id=challenge_id,
                occurred_at=at,
            )
        )
