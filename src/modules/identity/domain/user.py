from datetime import datetime
from enum import StrEnum, auto

from src.shared.const import AggregateRoot

from . import errors, events
from .types import UserId
from .value_objects import InvitationCode, PhoneNumber, normalize_name


class PlatformRole(StrEnum):
    ADMIN = auto()
    COUNSELOR = auto()
    USER = auto()


class AccountStatus(StrEnum):
    PENDING_ACTIVATION = auto()
    PROFILE_COMPLETION_PENDING = auto()
    ACTIVE = auto()


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()

    if (offset is None) or (offset.total_seconds() != 0):
        raise ValueError("identity timestamps must be timezone-aware UTC")


class User(AggregateRoot):
    user_id: UserId
    first_name: str
    last_name: str
    phone_number: PhoneNumber
    password_hash: str
    role: PlatformRole
    invitation_code: InvitationCode
    invited_by_user_id: UserId | None
    avatar: str | None
    education_level: str | None
    grade_level: str | None
    status: AccountStatus
    activated_at: datetime | None
    created_at: datetime
    updated_at: datetime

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
        avatar: str | None = None,
        education_level: str | None = None,
        grade_level: str | None = None,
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
        instance.avatar = avatar
        instance.education_level = education_level
        instance.grade_level = grade_level
        instance.status = status
        instance.activated_at = activated_at
        instance.created_at = created_at
        instance.updated_at = updated_at
        return instance

    @property
    def is_active(self) -> bool:
        return self.status is AccountStatus.ACTIVE

    @classmethod
    def from_verified_registration(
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
        avatar: str,
        education_level: str | None,
        grade_level: str | None,
        registered_at: datetime,
        completed_at: datetime,
    ) -> "User":
        if role not in (PlatformRole.USER, PlatformRole.COUNSELOR):
            raise errors.InvalidUserData("role is not available for registration")
        normalized_avatar = avatar.strip()
        if not normalized_avatar or len(normalized_avatar) > 100:
            raise errors.InvalidUserData("avatar must contain between 1 and 100 characters")
        normalized_education = cls._optional_profile_value(
            education_level, field="education_level"
        )
        normalized_grade = cls._optional_profile_value(grade_level, field="grade_level")
        if role is PlatformRole.USER:
            if normalized_education is None or normalized_grade is None:
                raise errors.InvalidUserData(
                    "education_level and grade_level are required for students"
                )
        elif normalized_education is not None or normalized_grade is not None:
            raise errors.InvalidUserData(
                "education_level and grade_level are only available for students"
            )

        instance = cls.rehydrate(
            user_id=user_id,
            first_name=first_name,
            last_name=last_name,
            phone_number=phone_number,
            password_hash=password_hash,
            role=role,
            invitation_code=invitation_code,
            invited_by_user_id=invited_by_user_id,
            status=AccountStatus.ACTIVE,
            activated_at=completed_at,
            created_at=registered_at,
            updated_at=completed_at,
        )
        instance.avatar = normalized_avatar
        instance.education_level = normalized_education
        instance.grade_level = normalized_grade
        instance._record(events.UserActivated(user_id=user_id, occurred_at=completed_at))
        if invited_by_user_id is not None:
            instance._record(
                events.InvitedUserActivated(
                    inviter_user_id=invited_by_user_id,
                    invitee_user_id=user_id,
                    occurred_at=completed_at,
                )
            )
        return instance

    @staticmethod
    def _optional_profile_value(value: str | None, *, field: str) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized or len(normalized) > 100:
            raise errors.InvalidUserData(
                f"{field} must contain between 1 and 100 characters"
            )
        return normalized
