import logging
import secrets
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.core.config import ENVS
from src.modules.events import OutboxWriter
from src.modules.learning_directory.application import CurriculumLookup
from src.shared.const import DBLock

from .. import domain
from ..infra import (
    JWT,
    HMACOTPCodeCodec,
    PasswordEncryptor,
    PostgresRegistrationRepository,
    PostgresUserRepository,
    RedisOTPStore,
    RedisRateLimiter,
)
from . import errors
from .models import (
    ChangeCurriculumCommand,
    CompleteRegistrationCommand,
    CurriculumSelection,
    InvitationSummary,
    LoginCommand,
    RegistrationCompletionResult,
    RegistrationNextAction,
    RegistrationProgress,
    StartRegistrationCommand,
    StudentProfile,
    TokenIdentity,
    TokenPair,
    UserProfile,
)

logger = logging.getLogger(__name__)
_INVITATION_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_INVITATION_CODE_ATTEMPTS = 5


def _integrity_constraint_name(error: IntegrityError) -> str | None:
    original_error = error.orig
    driver_error = original_error.__cause__ if original_error is not None else None
    for candidate in (original_error, driver_error):
        constraint_name = getattr(candidate, "constraint_name", None)
        if isinstance(constraint_name, str):
            return constraint_name
    return None


def _now() -> datetime:
    return datetime.now(UTC)


class AuthService:
    def __init__(
        self,
        *,
        repo: PostgresUserRepository,
        registration_repo: PostgresRegistrationRepository,
        session_maker: async_sessionmaker[AsyncSession],
        password_hasher: PasswordEncryptor,
        token_codec: JWT,
        otp_store: RedisOTPStore,
        otp_code_codec: HMACOTPCodeCodec,
        outbox_writer: OutboxWriter,
        curriculum_lookup: CurriculumLookup,
    ) -> None:
        self._repo = repo
        self._registration_repo = registration_repo
        self._session_maker = session_maker
        self._password_hasher = password_hasher
        self._token_codec = token_codec
        self._otp_store = otp_store
        self._otp_code_codec = otp_code_codec
        self._outbox_writer = outbox_writer
        self._curriculum_lookup = curriculum_lookup

    async def start_registration(
        self, command: StartRegistrationCommand
    ) -> RegistrationProgress:
        domain.validate_password(command.password)
        phone_number = domain.PhoneNumber(command.phone_number)

        async with self._session_maker.begin() as session:
            registration_state = await self._registration_repo.get_state_by_phone(
                session, phone_number
            )
            existing_user = (
                registration_state
                if isinstance(registration_state, domain.User)
                else None
            )
            registration = (
                registration_state
                if isinstance(registration_state, domain.Registration)
                else None
            )
            if registration is None:
                if existing_user is not None:
                    if self._password_hasher.verify(
                        command.password, existing_user.password_hash
                    ):
                        raise errors.UserAlreadyExists()

                    return RegistrationProgress(
                        next_action=RegistrationNextAction.VERIFY_PHONE,
                        user_id=existing_user.user_id,
                        challenge_id=domain.OtpChallengeId(uuid7()),
                    )

                now = _now()
                challenge_id = domain.OtpChallengeId(uuid7())
                registration = domain.Registration(
                    user_id=domain.UserId(uuid7()),
                    challenge_id=challenge_id,
                    phone_number=phone_number,
                    password_hash=self._password_hasher.hash(command.password),
                    registered_at=now,
                )
                try:
                    await self._registration_repo.add(session, registration)
                    await self._outbox_writer.write(
                        session=session,
                        events=registration.collect_events(),
                        schema_version=1,
                    )
                except IntegrityError as error:
                    if (
                        _integrity_constraint_name(error)
                        == "uq_identity_accounts_phone_number"
                    ):
                        raise errors.UserAlreadyExists() from error
                    raise

                return RegistrationProgress(
                    next_action=RegistrationNextAction.VERIFY_PHONE,
                    user_id=registration.user_id,
                    challenge_id=challenge_id,
                )

            password_matches = self._password_hasher.verify(
                command.password, registration.password_hash
            )
            if (registration.phone_is_verified) and (password_matches):
                return RegistrationProgress(
                    next_action=RegistrationNextAction.COMPLETE_PROFILE,
                    user_id=registration.user_id,
                    registration_token=self._token_codec.create_registration(
                        registration.user_id
                    ),
                )

            if not await self._otp_store.reserve_resend(user_id=registration.user_id):
                raise errors.OTPRateLimited("OTP resend limit reached")

            challenge_id = domain.OtpChallengeId(uuid7())
            replacement_hash = (
                None
                if password_matches
                else self._password_hasher.hash(command.password)
            )
            registration.request_otp(
                challenge_id=challenge_id,
                at=_now(),
                replacement_password_hash=replacement_hash,
            )
            await self._registration_repo.update(session, registration)
            await self._outbox_writer.write(
                session=session,
                events=registration.collect_events(),
                schema_version=1,
            )

            return RegistrationProgress(
                next_action=RegistrationNextAction.VERIFY_PHONE,
                user_id=registration.user_id,
                challenge_id=challenge_id,
            )

    async def verify_registration_otp(
        self, *, challenge_id: domain.OtpChallengeId, code: str
    ) -> RegistrationProgress:
        verification = await self._otp_store.verify(
            challenge_id=challenge_id,
            code_digest=self._otp_code_codec.digest(code),
        )
        if (verification is None) or (not verification.valid):
            if (verification is not None) and (verification.exhausted):
                raise errors.OTPRateLimited("OTP verification attempts exhausted")

            raise errors.InvalidOTP()

        async with self._session_maker.begin() as session:
            registration = await self._registration_repo.get_by_id(
                session, verification.user_id
            )
            if registration is None:
                raise errors.InvalidOTP()

            password_updated = registration.verify_phone(at=_now())
            await self._registration_repo.update(session, registration)

        try:
            await self._otp_store.invalidate(
                challenge_id=challenge_id,
                user_id=verification.user_id,
            )
        except Exception:
            logger.exception("Failed to invalidate a verified registration OTP")

        return RegistrationProgress(
            next_action=RegistrationNextAction.COMPLETE_PROFILE,
            user_id=registration.user_id,
            registration_token=self._token_codec.create_registration(
                registration.user_id
            ),
            password_updated=password_updated,
        )

    async def get_registration_progress(
        self, registration_token: str
    ) -> RegistrationProgress:
        try:
            user_id = self._token_codec.decode_registration(registration_token)
        except Exception as error:
            raise errors.RegistrationAuthenticationRequired() from error

        async with self._session_maker() as session:
            registration = await self._registration_repo.get_by_id(session, user_id)
        if (registration is None) or (not registration.phone_is_verified):
            raise errors.RegistrationAuthenticationRequired()

        return RegistrationProgress(
            next_action=RegistrationNextAction.COMPLETE_PROFILE,
            user_id=user_id,
        )

    async def complete_registration(
        self, command: CompleteRegistrationCommand
    ) -> RegistrationCompletionResult:
        try:
            registration_user_id = self._token_codec.decode_registration(
                command.registration_token
            )
        except Exception as error:
            raise errors.RegistrationAuthenticationRequired() from error

        supplied_referral_code = (
            domain.InvitationCode(command.referral_code)
            if command.referral_code is not None
            else None
        )
        for attempt in range(_INVITATION_CODE_ATTEMPTS):
            invitation_code = domain.InvitationCode(
                "".join(
                    secrets.choice(_INVITATION_ALPHABET)
                    for _ in range(ENVS.VALIDATION.USER_INVITATION_CODE_LENGTH)
                )
            )
            try:
                async with self._session_maker.begin() as session:
                    registration = await self._registration_repo.get_by_id(
                        session, registration_user_id
                    )
                    if (registration is None) or (not registration.phone_is_verified):
                        raise errors.RegistrationStateConflict()

                    inviter_user_id: domain.UserId | None = None
                    if supplied_referral_code is not None:
                        inviter_user_id = (
                            await self._repo.get_active_by_invitation_code(
                                session, supplied_referral_code
                            )
                        )
                        if inviter_user_id is None:
                            raise errors.InvalidInvitationCode()

                    completed_at = _now()
                    if command.role is domain.PlatformRole.USER and (
                        command.curriculum_id is None
                        or not await self._curriculum_lookup.is_selectable(
                            session, command.curriculum_id
                        )
                    ):
                        raise errors.InvalidCurriculumSelection()

                    user = domain.User.from_verified_registration(
                        user_id=registration.user_id,
                        first_name=command.first_name,
                        last_name=command.last_name,
                        phone_number=registration.phone_number,
                        password_hash=registration.password_hash,
                        role=command.role,
                        invitation_code=invitation_code,
                        invited_by_user_id=inviter_user_id,
                        avatar=command.avatar,
                        curriculum_id=command.curriculum_id,
                        registered_at=registration.created_at,
                        completed_at=completed_at,
                    )
                    if not await self._registration_repo.complete(session, user):
                        raise errors.RegistrationStateConflict()

                    await self._outbox_writer.write(
                        session=session,
                        events=user.collect_events(),
                        schema_version=1,
                    )

            except IntegrityError as error:
                if (
                    _integrity_constraint_name(error)
                    == "uq_identity_profiles_invitation_code"
                    and attempt + 1 < _INVITATION_CODE_ATTEMPTS
                ):
                    continue

                raise

            identity = TokenIdentity(user_id=user.user_id, role=user.role)

            return RegistrationCompletionResult(
                user_id=user.user_id,
                tokens=TokenPair(
                    access_token=self._token_codec.create_access(identity),
                    refresh_token=self._token_codec.create_refresh(user.user_id),
                ),
            )

        raise errors.IdentityApplicationError("could not allocate an invitation code")

    async def change_curriculum(
        self, command: ChangeCurriculumCommand
    ) -> CurriculumSelection:
        if command.actor.role is not domain.PlatformRole.USER:
            raise errors.IdentityAccessDenied()
        async with self._session_maker.begin() as session:
            if not await self._curriculum_lookup.is_selectable(
                session, command.curriculum_id
            ):
                raise errors.InvalidCurriculumSelection()
            user = await self._repo.get_by_id(
                session, command.actor.user_id, DBLock(is_active=False)
            )
            if user is None or not user.is_active:
                raise errors.AuthenticationFailed()
            user.change_curriculum(command.curriculum_id, at=_now())
            if not await self._repo.update_curriculum(session, user):
                raise errors.AuthenticationFailed()
            await self._outbox_writer.write(
                session=session,
                events=user.collect_events(),
                schema_version=1,
            )
        return CurriculumSelection(curriculum_id=command.curriculum_id)

    async def login(self, command: LoginCommand) -> TokenPair:
        try:
            phone_number = domain.PhoneNumber(command.phone_number)
        except domain.InvalidPhoneNumber as error:
            raise errors.AuthenticationFailed("invalid credentials") from error

        async with self._session_maker() as session:
            user = await self._repo.get_by_phone(session, phone_number)

        if (user is None) or (
            not self._password_hasher.verify(command.password, user.password_hash)
        ):
            raise errors.AuthenticationFailed("invalid credentials")

        if not user.is_active:
            raise errors.ActivationRequired("account activation is required")

        identity = TokenIdentity(user_id=user.user_id, role=user.role)
        return TokenPair(
            access_token=self._token_codec.create_access(identity),
            refresh_token=self._token_codec.create_refresh(user.user_id),
        )

    async def refresh(self, refresh_token: str) -> TokenPair:
        user_id = self._token_codec.decode_refresh(refresh_token)

        async with self._session_maker() as session:
            user = await self._repo.get_by_id(session, user_id, DBLock(is_active=False))

        if user is None:
            raise errors.AuthenticationFailed("invalid credentials")

        if not user.is_active:
            raise errors.ActivationRequired("account activation is required")

        identity = TokenIdentity(user_id=user.user_id, role=user.role)
        return TokenPair(
            access_token=self._token_codec.create_access(identity),
            refresh_token=self._token_codec.create_refresh(user.user_id),
        )


class IdentityQueryService:
    def __init__(
        self,
        *,
        repo: PostgresUserRepository,
        session_maker: async_sessionmaker[AsyncSession],
        rate_limiter: RedisRateLimiter | None = None,
        lookup_rate_limit_requests: int,
        lookup_rate_limit_window_seconds: int,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._rate_limiter = rate_limiter
        self._lookup_rate_limit_requests = lookup_rate_limit_requests
        self._lookup_rate_limit_window_seconds = lookup_rate_limit_window_seconds

    async def get_invitation_summary(
        self, *, user_id: domain.UserId
    ) -> InvitationSummary:
        async with self._session_maker() as session:
            record = await self._repo.get_invitation_summary(session, user_id)

        if record is None:
            raise errors.AuthenticationFailed()

        return InvitationSummary(
            invitation_code=domain.InvitationCode(record.invitation_code),
            activated_invite_count=record.activated_invite_count,
        )

    async def get_avatar(self, *, user_id: domain.UserId) -> str:
        async with self._session_maker() as session:
            avatar = await self._repo.get_avatar(session, user_id)

        if avatar is None:
            raise errors.AuthenticationFailed()

        return avatar

    async def get_curriculum(self, *, identity: TokenIdentity) -> CurriculumSelection:
        if identity.role is not domain.PlatformRole.USER:
            raise errors.IdentityAccessDenied()
        async with self._session_maker() as session:
            curriculum_id = await self._repo.get_active_student_curriculum_id(
                session, identity.user_id
            )
        if curriculum_id is None:
            raise errors.AuthenticationFailed()
        return CurriculumSelection(curriculum_id=curriculum_id)

    async def get_student_curriculum(
        self, *, requester: TokenIdentity, user_id: domain.UserId
    ) -> CurriculumSelection:
        if requester.role not in (
            domain.PlatformRole.COUNSELOR,
            domain.PlatformRole.ADMIN,
        ):
            raise errors.IdentityAccessDenied()

        async with self._session_maker() as session:
            curriculum_id = await self._repo.get_active_student_curriculum_id(
                session, user_id
            )

        if curriculum_id is None:
            raise errors.StudentNotFound()
        return CurriculumSelection(curriculum_id=curriculum_id)

    async def lookup_counselor_by_phone(
        self, *, requester: TokenIdentity, phone_number: str
    ) -> UserProfile:
        if requester.role is not domain.PlatformRole.USER:
            raise errors.IdentityAccessDenied()

        if self._rate_limiter is not None:
            allowed = await self._rate_limiter.is_allowed(
                key=f"rate_limit:counselor_lookup:{requester.user_id}",
                limit=self._lookup_rate_limit_requests,
                window_seconds=self._lookup_rate_limit_window_seconds,
            )
            if not allowed:
                raise errors.LookupRateLimited()

        normalized_phone = domain.PhoneNumber(phone_number)
        async with self._session_maker() as session:
            record = await self._repo.get_active_counselor_profile_by_phone(
                session, normalized_phone
            )
        if record is None:
            raise errors.CounselorNotFound()

        return UserProfile(
            user_id=record.user_id,
            avatar=record.avatar,
            full_name=f"{record.first_name.strip()} {record.last_name.strip()}",
        )

    async def lookup_student_by_phone(
        self, *, requester: TokenIdentity, phone_number: str
    ) -> StudentProfile:
        if requester.role not in (
            domain.PlatformRole.COUNSELOR,
            domain.PlatformRole.ADMIN,
        ):
            raise errors.IdentityAccessDenied()

        normalized_phone = domain.PhoneNumber(phone_number)
        async with self._session_maker() as session:
            record = await self._repo.get_active_student_profile_by_phone(
                session, normalized_phone
            )

        if record is None:
            raise errors.StudentNotFound()
        return StudentProfile(
            user_id=record.user_id,
            first_name=record.first_name,
            last_name=record.last_name,
        )

    async def resolve_profiles(
        self, *, user_ids: tuple[domain.UserId, ...]
    ) -> tuple[UserProfile, ...]:
        unique_ids: tuple[domain.UserId, ...] = tuple(dict.fromkeys(user_ids))
        async with self._session_maker() as session:
            records = await self._repo.get_active_profiles_by_ids(session, unique_ids)

        record_ids: set[domain.UserId] = {record.user_id for record in records}
        if len(record_ids) != len(unique_ids):
            raise errors.UserProfilesNotFound()

        resolved: list[UserProfile] = []
        for user_id in unique_ids:
            record = next(record for record in records if record.user_id == user_id)
            resolved.append(
                UserProfile(
                    user_id=record.user_id,
                    avatar=record.avatar,
                    full_name=f"{record.first_name.strip()} {record.last_name.strip()}",
                )
            )
        return tuple(resolved)
