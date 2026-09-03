from datetime import datetime
from uuid import UUID

from redis.asyncio import Redis

from src.core.config import ENVS
from src.modules.events import EventHandlerContext, register_handler
from src.shared.const import DBLock, Environment

from .. import domain
from ..infra import (
    ConsoleOTPNotifier,
    HMACOTPCodeCodec,
    PostgresRegistrationRepository,
    PostgresUserRepository,
    RedisOTPStore,
)


def _otp_components(redis_client: Redis) -> tuple[RedisOTPStore, HMACOTPCodeCodec]:
    store = RedisOTPStore(
        redis=redis_client,
        ttl_seconds=ENVS.OTP.TTL_SECONDS,
        max_verify_attempts=ENVS.OTP.MAX_VERIFY_ATTEMPTS,
        resend_cooldown_seconds=ENVS.OTP.RESEND_COOLDOWN_SECONDS,
        max_resends_per_window=ENVS.OTP.MAX_RESENDS_PER_WINDOW,
        resend_window_seconds=ENVS.OTP.RESEND_WINDOW_SECONDS,
    )
    codec = HMACOTPCodeCodec(
        secret_key=ENVS.OTP.SECRET_KEY,
        code_length=ENVS.OTP.CODE_LENGTH,
    )
    return store, codec


async def _issue_otp(
    *,
    event_id: object,
    user_id: domain.UserId,
    challenge_id: domain.OtpChallengeId,
    occurred_at: object,
    context: EventHandlerContext,
) -> None:
    if (not isinstance(event_id, UUID)) or (not isinstance(occurred_at, datetime)):
        raise TypeError("invalid OTP event metadata")

    repo = PostgresUserRepository()
    async with context.session_maker() as session:
        user = await repo.get_by_id(session, user_id, DBLock(is_active=False))

    if (user is None) or (user.is_active):
        return

    if ENVS.ENVIRONMENT is Environment.PRODUCTION:
        raise RuntimeError("ConsoleOTPNotifier is not allowed in production")
        # TODO - Send a real SMS OTP in production

    store, codec = _otp_components(context.redis_client)
    code = codec.code(challenge_id)
    should_notify = await store.issue(
        event_id=event_id,
        challenge_id=challenge_id,
        user_id=user_id,
        code_digest=codec.digest(code),
        issued_at=occurred_at,
    )
    if should_notify:
        await ConsoleOTPNotifier().send(
            phone_number=user.phone_number,
            code=code,
            event_id=event_id,
        )


@register_handler(domain.UserRegistered)
async def issue_registration_otp(
    event: domain.UserRegistered, context: EventHandlerContext
) -> None:
    await _issue_otp(
        event_id=event.event_id,
        user_id=event.user_id,
        challenge_id=event.challenge_id,
        occurred_at=event.occurred_at,
        context=context,
    )


@register_handler(domain.UserOTPResendRequested)
async def issue_resent_otp(
    event: domain.UserOTPResendRequested, context: EventHandlerContext
) -> None:
    await _issue_otp(
        event_id=event.event_id,
        user_id=event.user_id,
        challenge_id=event.challenge_id,
        occurred_at=event.occurred_at,
        context=context,
    )


async def _issue_registration_otp(
    *,
    event_id: object,
    user_id: domain.UserId,
    challenge_id: domain.OtpChallengeId,
    occurred_at: object,
    context: EventHandlerContext,
) -> None:
    if (not isinstance(event_id, UUID)) or (not isinstance(occurred_at, datetime)):
        raise TypeError("invalid OTP event metadata")
    repo = PostgresRegistrationRepository()
    async with context.session_maker() as session:
        registration = await repo.get_by_id(session, user_id)
    if registration is None:
        return
    if ENVS.ENVIRONMENT is Environment.PRODUCTION:
        raise RuntimeError("ConsoleOTPNotifier is not allowed in production")
        # TODO - Send a real SMS OTP in production

    store, codec = _otp_components(context.redis_client)
    code = codec.code(challenge_id)
    should_notify = await store.issue(
        event_id=event_id,
        challenge_id=challenge_id,
        user_id=user_id,
        code_digest=codec.digest(code),
        issued_at=occurred_at,
    )
    if should_notify:
        await ConsoleOTPNotifier().send(
            phone_number=registration.phone_number,
            code=code,
            event_id=event_id,
        )


@register_handler(domain.RegistrationStarted)
async def issue_stepper_registration_otp(
    event: domain.RegistrationStarted, context: EventHandlerContext
) -> None:
    await _issue_registration_otp(
        event_id=event.event_id,
        user_id=event.user_id,
        challenge_id=event.challenge_id,
        occurred_at=event.occurred_at,
        context=context,
    )


@register_handler(domain.RegistrationOTPRequested)
async def issue_stepper_registration_resent_otp(
    event: domain.RegistrationOTPRequested, context: EventHandlerContext
) -> None:
    await _issue_registration_otp(
        event_id=event.event_id,
        user_id=event.user_id,
        challenge_id=event.challenge_id,
        occurred_at=event.occurred_at,
        context=context,
    )
