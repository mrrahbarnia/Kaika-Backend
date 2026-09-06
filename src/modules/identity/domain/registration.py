from datetime import datetime

from src.shared.const import AggregateRoot

from . import errors, events
from .types import OtpChallengeId, UserId
from .user import AccountStatus
from .value_objects import PhoneNumber


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("identity timestamps must be timezone-aware UTC")


class Registration(AggregateRoot):
    def __init__(
        self,
        *,
        user_id: UserId,
        challenge_id: OtpChallengeId,
        phone_number: PhoneNumber,
        password_hash: str,
        registered_at: datetime,
    ) -> None:
        super().__init__()
        _validate_utc(registered_at)
        if not password_hash:
            raise errors.InvalidUserData("password hash is required")

        self.user_id = user_id
        self.phone_number = phone_number
        self.password_hash = password_hash
        self.pending_password_hash: str | None = None
        self.status = AccountStatus.PENDING_ACTIVATION
        self.created_at = registered_at
        self.updated_at = registered_at
        self._record(
            events.RegistrationStarted(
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
        phone_number: PhoneNumber,
        password_hash: str,
        pending_password_hash: str | None,
        status: AccountStatus,
        created_at: datetime,
        updated_at: datetime,
    ) -> "Registration":
        _validate_utc(created_at)
        _validate_utc(updated_at)
        if updated_at < created_at:
            raise errors.InvalidUserData("updated_at cannot precede created_at")
        if status not in (
            AccountStatus.PENDING_ACTIVATION,
            AccountStatus.PROFILE_COMPLETION_PENDING,
        ):
            raise errors.InvalidUserData("account is not an incomplete registration")
        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.user_id = user_id
        instance.phone_number = phone_number
        instance.password_hash = password_hash
        instance.pending_password_hash = pending_password_hash
        instance.status = status
        instance.created_at = created_at
        instance.updated_at = updated_at
        return instance

    @property
    def phone_is_verified(self) -> bool:
        return self.status is AccountStatus.PROFILE_COMPLETION_PENDING

    def request_otp(
        self,
        *,
        challenge_id: OtpChallengeId,
        at: datetime,
        replacement_password_hash: str | None = None,
    ) -> None:
        _validate_utc(at)

        if at < self.created_at:
            raise errors.InvalidUserData("OTP request cannot precede registration")

        self.pending_password_hash = replacement_password_hash
        self.updated_at = at
        self._record(
            events.RegistrationOTPRequested(
                user_id=self.user_id,
                challenge_id=challenge_id,
                occurred_at=at,
            )
        )

    def verify_phone(self, *, at: datetime) -> bool:
        _validate_utc(at)

        if at < self.created_at:
            raise errors.InvalidUserData("verification cannot precede registration")

        password_updated = self.pending_password_hash is not None
        if self.pending_password_hash is not None:
            self.password_hash = self.pending_password_hash
            self.pending_password_hash = None

        self.status = AccountStatus.PROFILE_COMPLETION_PENDING
        self.updated_at = at

        return password_updated
