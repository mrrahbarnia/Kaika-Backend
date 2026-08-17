import logging
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.shared.const import DBLock

from .. import domain
from ..infra import (
    JWT,
    HMACOTPCodeCodec,
    PasswordEncryptor,
    PostgresUserRepository,
    RedisOTPStore,
)
from . import errors
from .models import (
    LoginCommand,
    RegisterCommand,
    RegisterResult,
    TokenIdentity,
    TokenPair,
)

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


class AuthService:
    def __init__(
        self,
        *,
        repo: PostgresUserRepository,
        session_maker: async_sessionmaker[AsyncSession],
        password_hasher: PasswordEncryptor,
        token_codec: JWT,
        otp_store: RedisOTPStore,
        otp_code_codec: HMACOTPCodeCodec,
        outbox_writer: OutboxWriter,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._password_hasher = password_hasher
        self._token_codec = token_codec
        self._otp_store = otp_store
        self._otp_code_codec = otp_code_codec
        self._outbox_writer = outbox_writer

    async def register(self, command: RegisterCommand) -> RegisterResult:
        domain.validate_password(command.password)

        phone_number = domain.PhoneNumber(command.phone_number)

        registered_at = _now()
        user_id = domain.UserId(uuid7())
        challenge_id = domain.OtpChallengeId(uuid7())

        user = domain.User(
            user_id=user_id,
            challenge_id=challenge_id,
            first_name=command.first_name,
            last_name=command.last_name,
            phone_number=phone_number,
            password_hash=self._password_hasher.hash(command.password),
            registered_at=registered_at,
        )

        try:
            async with self._session_maker.begin() as session:
                await self._repo.add(session, user)
                await self._outbox_writer.write(
                    session=session,
                    events=user.collect_events(),
                    schema_version=1,
                )
        except IntegrityError as error:
            raise errors.UserAlreadyExists(
                "phone number is already registered"
            ) from error

        return RegisterResult(user_id=user_id, challenge_id=challenge_id)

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

    async def verify_otp(
        self, *, challenge_id: domain.OtpChallengeId, code: str
    ) -> domain.UserId:
        verification = await self._otp_store.verify(
            challenge_id=challenge_id,
            code_digest=self._otp_code_codec.digest(code),
        )

        if (verification is None) or (not verification.valid):
            if (verification is not None) and (verification.exhausted):
                raise errors.OTPRateLimited("OTP verification attempts exhausted")
            raise errors.InvalidOTP("invalid or expired OTP")

        async with self._session_maker.begin() as session:
            user = await self._repo.get_by_id(
                session, verification.user_id, DBLock(is_active=True)
            )
            if user is None:
                raise errors.InvalidOTP("invalid or expired OTP")

            user.activate(at=_now())
            await self._repo.update(session, user)
            await self._outbox_writer.write(
                session=session,
                events=user.collect_events(),
                schema_version=1,
            )

        try:
            await self._otp_store.invalidate(
                challenge_id=challenge_id,
                user_id=verification.user_id,
            )
        except Exception:
            # PostgreSQL is authoritative and the challenge expires naturally.
            # Returning an error here would misreport a successful activation.
            logger.exception(
                "Failed to invalidate an OTP after successful account activation"
            )
        return verification.user_id

    async def resend_otp(self, phone_number_value: str) -> domain.OtpChallengeId | None:
        phone_number = domain.PhoneNumber(phone_number_value)

        async with self._session_maker.begin() as session:
            user = await self._repo.get_by_phone(session, phone_number)
            if (user is None) or (user.is_active):
                return None

            if not await self._otp_store.reserve_resend(user_id=user.user_id):
                raise errors.OTPRateLimited("OTP resend limit reached")

            challenge_id = domain.OtpChallengeId(uuid7())
            user.request_otp_resend(challenge_id=challenge_id, at=_now())

            await self._outbox_writer.write(
                session=session,
                events=user.collect_events(),
                schema_version=1,
            )

        return challenge_id
