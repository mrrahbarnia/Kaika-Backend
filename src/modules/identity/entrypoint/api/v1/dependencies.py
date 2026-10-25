from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.learning_directory.application import CurriculumLookup
from src.modules.learning_directory.entrypoint.api.v1.dependencies import (
    get_curriculum_lookup,
)
from src.shared.entrypoint.dependencies import get_redis_client
from src.shared.infra import SESSION_MAKER

from ....application import (
    ActiveStudentProfileLookup,
    AuthService,
    CounselorInvitationRecipientLookup,
    IdentityQueryService,
    NotificationRecipientDirectory,
    StudentCurriculumLookup,
)
from ....infra import (
    JWT,
    HMACOTPCodeCodec,
    PasswordEncryptor,
    PostgresActiveStudentProfileLookup,
    PostgresCounselorInvitationRecipientLookup,
    PostgresNotificationRecipientDirectory,
    PostgresRegistrationRepository,
    PostgresStudentCurriculumLookup,
    PostgresUserRepository,
    RedisOTPStore,
    RedisRateLimiter,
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
    curriculum_lookup: Annotated[CurriculumLookup, Depends(get_curriculum_lookup)],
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
        curriculum_lookup=curriculum_lookup,
    )


def get_rate_limiter(
    redis_client: Annotated[Redis, Depends(get_redis_client)],
) -> RedisRateLimiter:
    return RedisRateLimiter(redis=redis_client)


def get_identity_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_identity_session_maker)
    ],
    repo: Annotated[PostgresUserRepository, Depends(get_repo)],
    rate_limiter: Annotated[RedisRateLimiter, Depends(get_rate_limiter)],
) -> IdentityQueryService:
    return IdentityQueryService(
        repo=repo,
        session_maker=session_maker,
        rate_limiter=rate_limiter,
        lookup_rate_limit_requests=ENVS.IDENTITY.LOOKUP_RATE_LIMIT_REQUESTS,
        lookup_rate_limit_window_seconds=ENVS.IDENTITY.LOOKUP_RATE_LIMIT_WINDOW_SECONDS,
    )


def get_active_student_profile_lookup() -> ActiveStudentProfileLookup:
    return PostgresActiveStudentProfileLookup()


def get_counselor_invitation_recipient_lookup() -> (
    CounselorInvitationRecipientLookup
):
    return PostgresCounselorInvitationRecipientLookup()


def get_student_curriculum_lookup() -> StudentCurriculumLookup:
    return PostgresStudentCurriculumLookup()


def get_notification_recipient_directory() -> NotificationRecipientDirectory:
    return PostgresNotificationRecipientDirectory()
