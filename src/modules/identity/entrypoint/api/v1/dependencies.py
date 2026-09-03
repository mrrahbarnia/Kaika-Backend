from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.shared.entrypoint.dependencies import get_redis_client
from src.shared.infra import SESSION_MAKER

from ....application import (
    AuthService,
    IdentityQueryService,
    NotificationRecipientDirectory,
    StudentEligibilityLookup,
)
from ....infra import (
    JWT,
    HMACOTPCodeCodec,
    PasswordEncryptor,
    PostgresNotificationRecipientDirectory,
    PostgresRegistrationRepository,
    PostgresStudentEligibilityLookup,
    PostgresUserRepository,
    RedisOTPStore,
)


def get_password_encryptor() -> PasswordEncryptor:
    return PasswordEncryptor()


def get_jwt_service() -> JWT:
    return JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    )


def get_repo() -> PostgresUserRepository:
    return PostgresUserRepository()


def get_registration_repo() -> PostgresRegistrationRepository:
    return PostgresRegistrationRepository()


def get_identity_session_maker() -> async_sessionmaker[AsyncSession]:
    return SESSION_MAKER


def get_auth_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_identity_session_maker)
    ],
    repo: Annotated[PostgresUserRepository, Depends(get_repo)],
    registration_repo: Annotated[
        PostgresRegistrationRepository, Depends(get_registration_repo)
    ],
    password_hasher: Annotated[PasswordEncryptor, Depends(get_password_encryptor)],
    token_codec: Annotated[JWT, Depends(get_jwt_service)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
) -> AuthService:
    otp_codec = HMACOTPCodeCodec(
        secret_key=ENVS.OTP.SECRET_KEY,
        code_length=ENVS.OTP.CODE_LENGTH,
    )
    otp_store = RedisOTPStore(
        redis=redis_client,
        ttl_seconds=ENVS.OTP.TTL_SECONDS,
        max_verify_attempts=ENVS.OTP.MAX_VERIFY_ATTEMPTS,
        resend_cooldown_seconds=ENVS.OTP.RESEND_COOLDOWN_SECONDS,
        max_resends_per_window=ENVS.OTP.MAX_RESENDS_PER_WINDOW,
        resend_window_seconds=ENVS.OTP.RESEND_WINDOW_SECONDS,
    )
    return AuthService(
        repo=repo,
        registration_repo=registration_repo,
        session_maker=session_maker,
        password_hasher=password_hasher,
        token_codec=token_codec,
        otp_store=otp_store,
        otp_code_codec=otp_codec,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )


def get_identity_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_identity_session_maker)
    ],
    repo: Annotated[PostgresUserRepository, Depends(get_repo)],
) -> IdentityQueryService:
    return IdentityQueryService(repo=repo, session_maker=session_maker)


def get_student_eligibility_lookup() -> StudentEligibilityLookup:
    return PostgresStudentEligibilityLookup()


def get_notification_recipient_directory() -> NotificationRecipientDirectory:
    return PostgresNotificationRecipientDirectory()
