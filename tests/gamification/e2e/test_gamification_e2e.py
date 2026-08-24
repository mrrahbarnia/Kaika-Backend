import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.events import EventConsumer, OutboxWriter, RetryPolicy
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.gamification import application as gamification_application
from src.modules.gamification import domain as gamification_domain
from src.modules.gamification.infra import PostgresGamificationRepository
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.study import domain as study_domain
from src.shared.entrypoint.dependencies import get_session_maker

from .support import ContainerEndpoints


def _configure(endpoints: ContainerEndpoints) -> async_sessionmaker[AsyncSession]:
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port
    ENVS.JWT.SECRET_KEY = "gamification-e2e-secret"

    command.upgrade(Config("alembic.ini"), "head")
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _service(
    session_maker: async_sessionmaker[AsyncSession],
) -> gamification_application.GamificationService:
    settings = ENVS.GAMIFICATION
    return gamification_application.GamificationService(
        repo=PostgresGamificationRepository(),
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        max_frozen_days=settings.MAX_FROZEN_DAYS,
        daily_study_minutes=settings.DAILY_STUDY_MINUTES,
        xp_half_units_per_minute=settings.xp_half_units_per_minute,
        max_xp_session_minutes=settings.MAX_XP_SESSION_MINUTES,
        rest_max_days=settings.REST_MAX_DAYS,
        rest_lead_hours=settings.REST_LEAD_HOURS,
        rest_cooldown_days=settings.REST_COOLDOWN_DAYS,
        finalization_grace_minutes=settings.FINALIZATION_GRACE_MINUTES,
    )


@pytest.mark.e2e
def test_activation_session_delivery_maintenance_and_profile_api(
    gamification_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(gamification_containers)

    async def scenario() -> None:
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        load_handler_modules()
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        consumer = EventConsumer(
            repo=PostgresEventRepo(),
            session_maker=session_maker,
            redis_client=redis_client,
            registry=DEFAULT_REGISTRY,
            batch_size=20,
            lease_seconds=30,
            retry_policy=RetryPolicy(
                max_attempts=3,
                base_delay_seconds=0.01,
                backoff_multiplier=2,
                max_delay_seconds=0.1,
                jitter_ratio=0,
            ),
        )
        user_id = identity_domain.UserId(uuid4())
        started_at = datetime(2026, 8, 16, 10, 0, tzinfo=UTC)
        activation = identity_domain.UserActivated(
            user_id=user_id, occurred_at=started_at - timedelta(days=1)
        )
        completions = tuple(
            study_domain.StudySessionCompleted(
                session_id=study_domain.SessionId(uuid4()),
                room_id=study_domain.RoomId(uuid4()),
                user_id=study_domain.UserId(user_id),
                started_at=started_at + timedelta(minutes=offset * 5),
                completed_at=started_at + timedelta(minutes=(offset + 1) * 5),
                occurred_at=started_at + timedelta(minutes=(offset + 1) * 5),
            )
            for offset in range(4)
        )
        writer = OutboxWriter(PostgresEventRepo())
        async with session_maker.begin() as session:
            await writer.write(session=session, events=(activation,), schema_version=1)
        await consumer.run_once()
        async with session_maker.begin() as session:
            await writer.write(session=session, events=completions, schema_version=1)
        await consumer.run_once()

        # Direct redelivery uses the same durable receipt and must be a no-op.
        service = _service(session_maker)
        completion = completions[0]
        await service.process_study_session(
            event_id=completion.event_id,
            session_id=gamification_domain.SessionId(completion.session_id),
            user_id=gamification_domain.UserId(completion.user_id),
            started_at=completion.started_at,
            completed_at=completion.completed_at,
        )
        await service.run_maintenance(
            at=datetime(2026, 8, 17, 0, 15, tzinfo=UTC), batch_size=20
        )

        token = JWT(
            secret_key=ENVS.JWT.SECRET_KEY,
            algorithm=ENVS.JWT.ALGORITHM,
            access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
            refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
        ).create_access(
            TokenIdentity(user_id=user_id, role=identity_domain.PlatformRole.USER)
        )
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                response = await client.get(
                    "/v1/gamification/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
            assert response.status_code == 200
            payload = response.json()["data"]
            assert payload["xp"] == 10
            assert payload["streak_days"] == 1
            assert payload["frozen_days"] == 2
            assert payload["achievements"][0]["next"]["level"] == 1
            async with session_maker() as session:
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM gamification_xp_transactions "
                            "WHERE user_id = :user_id"
                        ),
                        {"user_id": user_id},
                    )
                    == 4
                )

            referral = identity_domain.InvitedUserActivated(
                inviter_user_id=user_id,
                invitee_user_id=identity_domain.UserId(uuid4()),
                occurred_at=started_at + timedelta(days=2),
            )
            async with session_maker.begin() as session:
                await writer.write(
                    session=session, events=(referral,), schema_version=1
                )
            delivered = await consumer.run_once()
            assert delivered.completed_deliveries == 1

            # Both transport redelivery and a distinct duplicate fact are no-ops.
            await service.process_invited_user_activated(
                event_id=referral.event_id,
                inviter_user_id=gamification_domain.UserId(referral.inviter_user_id),
                invitee_user_id=gamification_domain.UserId(referral.invitee_user_id),
                occurred_at=referral.occurred_at,
            )
            duplicate = identity_domain.InvitedUserActivated(
                inviter_user_id=user_id,
                invitee_user_id=referral.invitee_user_id,
                occurred_at=referral.occurred_at,
            )
            async with session_maker.begin() as session:
                await writer.write(
                    session=session, events=(duplicate,), schema_version=1
                )
            await consumer.run_once()

            updated = await service.get_profile(
                user_id=gamification_domain.UserId(user_id)
            )
            referral_family = next(
                item
                for item in updated.achievements
                if item.code is gamification_domain.AchievementCode.REFERRALS
            )
            assert updated.xp == 60
            assert referral_family.progress == 1
            assert referral_family.current is not None
            assert referral_family.current.level == 1
            assert referral_family.next is not None
            assert referral_family.next.required_progress == 5
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
