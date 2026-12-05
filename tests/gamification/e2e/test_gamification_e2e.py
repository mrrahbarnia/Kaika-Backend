import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.core.setup.lifespan as lifespan_module
from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.counselor_relations import domain as counselor_relations_domain
from src.modules.events import EventConsumer, OutboxWriter, RetryPolicy
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.exam_analysis import domain as exam_analysis_domain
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
    ENVS.JWT.SECRET_KEY = "gamification-e2e-secret-key-32-bytes"
    ENVS.GAMIFICATION.XP_PER_MINUTE = Decimal("0.5")
    ENVS.GAMIFICATION.DAILY_STUDY_MINUTES = 20

    async def _init_extensions() -> None:
        temp_engine = create_async_engine(ENVS.POSTGRESQL.get_url)
        async with temp_engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        await temp_engine.dispose()

    asyncio.run(_init_extensions())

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
        # [v2] rest_max_days=settings.REST_MAX_DAYS,
        # [v2] rest_lead_hours=settings.REST_LEAD_HOURS,
        # [v2] rest_cooldown_days=settings.REST_COOLDOWN_DAYS,
        finalization_grace_minutes=settings.FINALIZATION_GRACE_MINUTES,
    )


def _bootstrap_service(
    session_maker: async_sessionmaker[AsyncSession],
) -> gamification_application.GamificationBootstrapService:
    return gamification_application.GamificationBootstrapService(
        repo=PostgresGamificationRepository(), session_maker=session_maker
    )


class _NoopRedisClient:
    async def aclose(self) -> None:
        pass


def _consumer(
    session_maker: async_sessionmaker[AsyncSession], redis_client: Redis
) -> EventConsumer:
    return EventConsumer(
        repo=PostgresEventRepo(),
        session_maker=session_maker,
        redis_client=redis_client,
        registry=DEFAULT_REGISTRY,
        batch_size=100,
        lease_seconds=30,
        retry_policy=RetryPolicy(
            max_attempts=3,
            base_delay_seconds=0.01,
            backoff_multiplier=2,
            max_delay_seconds=0.1,
            jitter_ratio=0,
        ),
    )


def _access_token(
    user_id: identity_domain.UserId,
    role: identity_domain.PlatformRole = identity_domain.PlatformRole.USER,
) -> str:
    return JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    ).create_access(TokenIdentity(user_id=user_id, role=role))


def _completed_session(
    *,
    user_id: identity_domain.UserId,
    day: date,
    minutes: int,
    session_id: study_domain.SessionId | None = None,
    hour_after_tehran_midnight: int = 12,
) -> study_domain.StudySessionCompleted:
    started_at = gamification_domain.streak_day_start_utc(day) + timedelta(
        hours=hour_after_tehran_midnight
    )
    completed_at = started_at + timedelta(minutes=minutes)
    return study_domain.StudySessionCompleted(
        session_id=session_id or study_domain.SessionId(uuid4()),
        room_id=study_domain.RoomId(uuid4()),
        user_id=study_domain.UserId(user_id),
        started_at=started_at,
        completed_at=completed_at,
        occurred_at=completed_at,
    )


async def _process_session(
    service: gamification_application.GamificationService,
    completion: study_domain.StudySessionCompleted,
    *,
    event_id: UUID | None = None,
) -> None:
    await service.process_study_session(
        event_id=completion.event_id if event_id is None else event_id,
        session_id=gamification_domain.SessionId(completion.session_id),
        user_id=gamification_domain.UserId(completion.user_id),
        started_at=completion.started_at,
        completed_at=completion.completed_at,
    )


# def _maintenance_through(at: datetime) -> date:
#     today = gamification_domain.streak_date(at)
#     grace_boundary = gamification_domain.streak_day_start_utc(today) + timedelta(
#         minutes=ENVS.GAMIFICATION.FINALIZATION_GRACE_MINUTES
#     )
#     return today - timedelta(days=1 if at >= grace_boundary else 2)


@pytest.mark.e2e
def test_api_startup_seeds_missing_achievement_definitions_idempotently(
    gamification_containers: ContainerEndpoints,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_maker = _configure(gamification_containers)

    async def scenario() -> None:
        bootstrap = _bootstrap_service(session_maker)
        async with session_maker.begin() as session:
            await session.execute(
                text("DELETE FROM gamification_achievement_definitions")
            )

        assert await bootstrap.seed_required_data() == len(
            gamification_domain.INITIAL_ACHIEVEMENT_DEFINITIONS
        )

        async with session_maker.begin() as session:
            await session.execute(
                text(
                    "UPDATE gamification_achievement_definitions "
                    "SET required_progress = 8, reward_xp = 125, enabled = false "
                    "WHERE role = 'STUDENT' AND achievement_code = 'CONSISTENCY' AND level = 1"
                )
            )
            await session.execute(
                text(
                    "DELETE FROM gamification_achievement_definitions "
                    "WHERE role = 'STUDENT' AND achievement_code = 'REFERRALS' AND level = 3"
                )
            )

        monkeypatch.setattr(lifespan_module, "SESSION_MAKER", session_maker)
        monkeypatch.setattr(lifespan_module, "REDIS_CLIENT", _NoopRedisClient())
        async with app.router.lifespan_context(app):
            pass

        assert await bootstrap.seed_required_data() == 0
        async with session_maker() as session:
            rows = (
                (
                    await session.execute(
                        text(
                            "SELECT role::text AS role, achievement_code::text AS code, level, "
                            "required_progress, reward_xp, reward_frozen_days, enabled "
                            "FROM gamification_achievement_definitions "
                            "ORDER BY role, achievement_code, level"
                        )
                    )
                )
                .mappings()
                .all()
            )
        assert len(rows) == len(gamification_domain.INITIAL_ACHIEVEMENT_DEFINITIONS)
        preserved = next(
            row
            for row in rows
            if row["role"] == "STUDENT"
            and row["code"] == "CONSISTENCY"
            and row["level"] == 1
        )
        assert preserved["required_progress"] == 8
        assert preserved["reward_xp"] == 125
        assert preserved["enabled"] is False

        async with session_maker.begin() as session:
            await session.execute(
                text(
                    "UPDATE gamification_achievement_definitions "
                    "SET required_progress = 7, reward_xp = 100, enabled = true "
                    "WHERE role = 'STUDENT' AND achievement_code = 'CONSISTENCY' AND level = 1"
                )
            )

        unavailable_engine = create_async_engine(
            "postgresql+asyncpg://unavailable:unavailable@127.0.0.1:1/unavailable",
            connect_args={"timeout": 0.1},
        )
        try:
            unavailable_session_maker = async_sessionmaker(
                unavailable_engine, expire_on_commit=False
            )
            with pytest.raises(OSError):
                await _bootstrap_service(unavailable_session_maker).seed_required_data()
        finally:
            await unavailable_engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_activation_session_delivery_maintenance_and_profile_api(
    gamification_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(gamification_containers)

    async def scenario() -> None:
        load_handler_modules()
        await _bootstrap_service(session_maker).seed_required_data()
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        redis_client = Redis.from_url(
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
        immediate = await service.get_profile(
            user_id=gamification_domain.UserId(user_id)
        )
        assert immediate.xp == 10
        assert immediate.streak_days == 1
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
                headers = {"Authorization": f"Bearer {token}"}
                response = await client.get(
                    "/v1/gamification/me/progress", headers=headers
                )
                assert response.status_code == 200
                payload = response.json()["data"]
                assert payload["current_xp"] == 10
                assert payload["current_level"] == 1
                assert payload["current_streak_days"] == 1
                assert payload["longest_streak_days"] == 1
                assert payload["remained_frozen_days"] == 2
                assert payload["total_study_minutes"] == 20
                assert payload["current_student_count"] is None
                assert payload["peak_student_count"] is None
                assert payload["registered_at"] is None

                # Target user progress
                user_prog_resp = await client.get(
                    f"/v1/gamification/users/{user_id}/progress", headers=headers
                )
                assert user_prog_resp.status_code == 200
                user_prog = user_prog_resp.json()["data"]
                assert user_prog["role"] == gamification_domain.GamificationRole.STUDENT
                assert user_prog["current_xp"] == 10
                assert user_prog["longest_streak_days"] == 1
                assert user_prog["total_study_minutes"] == 20
                assert user_prog["registered_at"] is None

                # My achievements
                ach_resp = await client.get(
                    "/v1/gamification/me/achievements", headers=headers
                )
                assert ach_resp.status_code == 200
                ach_payload = ach_resp.json()["data"]
                assert ach_payload["achievements"][0]["next"]["level"] == 1

                # Target user achievements
                user_ach_resp = await client.get(
                    f"/v1/gamification/users/{user_id}/achievements", headers=headers
                )
                assert user_ach_resp.status_code == 200
                assert (
                    user_ach_resp.json()["data"]["role"]
                    == gamification_domain.GamificationRole.STUDENT
                )

                # My streaks (past completed day)
                study_day = date(2026, 8, 16)
                streaks_resp = await client.get(
                    f"/v1/gamification/me/streaks?from_date={study_day}&to_date={study_day}",
                    headers=headers,
                )
                assert streaks_resp.status_code == 200
                streaks_data = streaks_resp.json()["data"]["days"]
                assert len(streaks_data) == 1
                assert (
                    streaks_data[0]["status"]
                    == gamification_domain.StreakDateStatus.COMPLETED
                )

                # Today (in progress)
                today = gamification_domain.streak_date(datetime.now(UTC))
                today_resp = await client.get(
                    f"/v1/gamification/me/streaks?from_date={today}&to_date={today}",
                    headers=headers,
                )
                assert today_resp.status_code == 200
                assert (
                    today_resp.json()["data"]["days"][0]["status"]
                    == gamification_domain.StreakDateStatus.IN_PROGRESS
                )

                # Future day
                future_day = today + timedelta(days=1)
                future_resp = await client.get(
                    f"/v1/gamification/me/streaks?from_date={future_day}&to_date={future_day}",
                    headers=headers,
                )
                assert future_resp.status_code == 200
                assert (
                    future_resp.json()["data"]["days"][0]["status"]
                    == gamification_domain.StreakDateStatus.FUTURE
                )

                # Target user streaks
                user_streaks_resp = await client.get(
                    f"/v1/gamification/users/{user_id}/streaks?from_date={study_day}&to_date={study_day}",
                    headers=headers,
                )
                assert user_streaks_resp.status_code == 200

                # Date range > 31 days returns 422
                invalid_range_resp = await client.get(
                    f"/v1/gamification/me/streaks?from_date={today}&to_date={today + timedelta(days=32)}",
                    headers=headers,
                )
                assert invalid_range_resp.status_code == 422

                xp_response = await client.get(
                    "/v1/gamification/me/xp",
                    headers=headers,
                )
                assert xp_response.status_code == 200
                xp_payload = xp_response.json()["data"]
                assert xp_payload == {
                    "current_xp": 10,
                    "current_level": 1,
                    "next_level": 2,
                    "required_xp_for_next_level": 50,
                }

                openapi = app.openapi()
                xp_schema = openapi["components"]["schemas"]["XPProgressOut"]
                assert {
                    "current_xp",
                    "current_level",
                    "next_level",
                    "required_xp_for_next_level",
                } <= set(xp_schema["properties"])
                assert xp_schema["required"] == [
                    "current_xp",
                    "current_level",
                    "next_level",
                    "required_xp_for_next_level",
                ]
                assert xp_schema["properties"]["next_level"]["anyOf"] == [
                    {"type": "integer"},
                    {"type": "null"},
                ]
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

                max_user_id = identity_domain.UserId(uuid4())
                max_day = date(2026, 9, 1)
                await service.ensure_profile(
                    user_id=gamification_domain.UserId(max_user_id),
                    at=gamification_domain.streak_day_start_utc(max_day),
                )
                for offset in range(9):
                    await _process_session(
                        service,
                        _completed_session(
                            user_id=max_user_id,
                            day=max_day + timedelta(days=offset),
                            minutes=120,
                        ),
                    )
                max_token = JWT(
                    secret_key=ENVS.JWT.SECRET_KEY,
                    algorithm=ENVS.JWT.ALGORITHM,
                    access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
                    refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
                ).create_access(
                    TokenIdentity(
                        user_id=max_user_id, role=identity_domain.PlatformRole.USER
                    )
                )
                max_response = await client.get(
                    "/v1/gamification/me/xp",
                    headers={"Authorization": f"Bearer {max_token}"},
                )
                assert max_response.status_code == 200
                max_payload = max_response.json()["data"]
                assert max_payload["current_level"] == 5
                assert max_payload["next_level"] is None
                assert max_payload["required_xp_for_next_level"] is None

            while (await consumer.run_once()).completed_deliveries > 0:
                pass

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


@pytest.mark.e2e
def test_xp_boundaries_late_delivery_achievements_and_monthly_refill(
    gamification_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(gamification_containers)

    async def scenario() -> None:
        load_handler_modules()
        await _bootstrap_service(session_maker).seed_required_data()
        service = _service(session_maker)

        short_user_id = identity_domain.UserId(uuid4())
        short_day = date(2025, 6, 1)
        await service.ensure_profile(
            user_id=gamification_domain.UserId(short_user_id),
            at=gamification_domain.streak_day_start_utc(short_day),
        )
        await _process_session(
            service,
            _completed_session(user_id=short_user_id, day=short_day, minutes=5),
        )
        short_profile = await service.get_profile(
            user_id=gamification_domain.UserId(short_user_id)
        )
        assert short_profile.xp == 3
        assert short_profile.streak_days == 0

        late_user_id = identity_domain.UserId(uuid4())
        late_day = date(2025, 6, 10)
        await service.ensure_profile(
            user_id=gamification_domain.UserId(late_user_id),
            at=gamification_domain.streak_day_start_utc(late_day),
        )
        await service.run_maintenance(
            at=gamification_domain.streak_day_start_utc(late_day + timedelta(days=1))
            + timedelta(minutes=ENVS.GAMIFICATION.FINALIZATION_GRACE_MINUTES),
            batch_size=20,
        )

        late_session = _completed_session(
            user_id=late_user_id, day=late_day, minutes=21
        )
        capped_session = _completed_session(
            user_id=late_user_id,
            day=late_day,
            minutes=10 * 60,
            hour_after_tehran_midnight=1,
        )
        subminute_session = _completed_session(
            user_id=late_user_id, day=late_day, minutes=0
        )
        await _process_session(service, late_session)
        await _process_session(service, capped_session)
        await _process_session(service, subminute_session)

        late_profile = await service.get_profile(
            user_id=gamification_domain.UserId(late_user_id)
        )
        assert late_profile.xp == 131
        assert late_profile.level == 3
        assert late_profile.streak_days == 0
        async with session_maker() as session:
            assert (
                await session.scalar(
                    text(
                        "SELECT count(*) FROM gamification_daily_activity "
                        "WHERE user_id = :user_id"
                    ),
                    {"user_id": late_user_id},
                )
                == 0
            )
            assert (
                await session.scalar(
                    text(
                        "SELECT count(*) FROM gamification_xp_transactions "
                        "WHERE user_id = :user_id"
                    ),
                    {"user_id": late_user_id},
                )
                == 2
            )

        achievement_user_id = identity_domain.UserId(uuid4())
        first_day = date(2025, 7, 1)
        await service.ensure_profile(
            user_id=gamification_domain.UserId(achievement_user_id),
            at=gamification_domain.streak_day_start_utc(first_day),
        )
        for offset in range(7):
            await _process_session(
                service,
                _completed_session(
                    user_id=achievement_user_id,
                    day=first_day + timedelta(days=offset),
                    minutes=20,
                ),
            )
        immediate_achievement = await service.get_profile(
            user_id=gamification_domain.UserId(achievement_user_id)
        )
        assert immediate_achievement.streak_days == 7
        assert immediate_achievement.xp == 170
        maintenance_at = gamification_domain.streak_day_start_utc(
            first_day + timedelta(days=7)
        ) + timedelta(minutes=ENVS.GAMIFICATION.FINALIZATION_GRACE_MINUTES)
        await service.run_maintenance(at=maintenance_at, batch_size=20)

        achieved = await service.get_profile(
            user_id=gamification_domain.UserId(achievement_user_id)
        )
        consistency = next(
            item
            for item in achieved.achievements
            if item.code is gamification_domain.AchievementCode.CONSISTENCY
        )
        assert achieved.xp == 170
        assert achieved.level == 3
        assert achieved.streak_days == 7
        assert consistency.current is not None
        assert consistency.current.level == 1
        assert consistency.next is not None
        assert consistency.next.level == 2

        pending_user_id = identity_domain.UserId(uuid4())
        pending_first_day = date(2025, 7, 20)
        await service.ensure_profile(
            user_id=gamification_domain.UserId(pending_user_id),
            at=gamification_domain.streak_day_start_utc(pending_first_day),
        )
        future_source = gamification_domain.ActivitySourceCode("future_activity")
        second_day = pending_first_day + timedelta(days=1)
        await service.process_streak_qualification(
            event_id=uuid4(),
            user_id=gamification_domain.UserId(pending_user_id),
            activity_date=second_day,
            source_code=future_source,
            source_key="future-activity:second-day",
            qualified_at=gamification_domain.streak_day_start_utc(second_day),
        )
        pending_profile = await service.get_profile(
            user_id=gamification_domain.UserId(pending_user_id)
        )
        assert pending_profile.streak_days == 0
        async with session_maker() as session:
            pending_status = await session.scalar(
                text(
                    "SELECT status::text "
                    "FROM gamification_streak_day_decisions "
                    "WHERE user_id = :user_id AND activity_date = :activity_date"
                ),
                {
                    "user_id": pending_user_id,
                    "activity_date": second_day,
                },
            )
            assert pending_status == "QUALIFIED_PENDING"

        await service.process_streak_qualification(
            event_id=uuid4(),
            user_id=gamification_domain.UserId(pending_user_id),
            activity_date=pending_first_day,
            source_code=future_source,
            source_key="future-activity:first-day",
            qualified_at=gamification_domain.streak_day_start_utc(pending_first_day),
        )
        reconciled_profile = await service.get_profile(
            user_id=gamification_domain.UserId(pending_user_id)
        )
        assert reconciled_profile.streak_days == 2
        await service.process_streak_qualification(
            event_id=uuid4(),
            user_id=gamification_domain.UserId(pending_user_id),
            activity_date=pending_first_day,
            source_code=future_source,
            source_key="future-activity:first-day",
            qualified_at=gamification_domain.streak_day_start_utc(pending_first_day),
        )
        duplicate_qualification_profile = await service.get_profile(
            user_id=gamification_domain.UserId(pending_user_id)
        )
        assert duplicate_qualification_profile.streak_days == 2

        before_repeat = achieved
        await service.run_maintenance(at=maintenance_at, batch_size=20)
        after_repeat = await service.get_profile(
            user_id=gamification_domain.UserId(achievement_user_id)
        )
        assert after_repeat == before_repeat

        refill_user_id = identity_domain.UserId(uuid4())
        month_day = date(2025, 8, 29)
        await service.ensure_profile(
            user_id=gamification_domain.UserId(refill_user_id),
            at=gamification_domain.streak_day_start_utc(month_day),
        )
        await _process_session(
            service,
            _completed_session(user_id=refill_user_id, day=month_day, minutes=20),
        )
        await service.run_maintenance(
            at=gamification_domain.streak_day_start_utc(date(2025, 9, 1))
            + timedelta(minutes=ENVS.GAMIFICATION.FINALIZATION_GRACE_MINUTES),
            batch_size=20,
        )
        refilled = await service.get_profile(
            user_id=gamification_domain.UserId(refill_user_id)
        )
        assert refilled.streak_days == 1
        assert refilled.frozen_days == ENVS.GAMIFICATION.MAX_FROZEN_DAYS

        load_handler_modules()
        redis_client = Redis.from_url(
            ENVS.REDIS.get_url, decode_responses=False
        )
        try:
            consumer = _consumer(session_maker, redis_client)
            await consumer.run_once()
            await consumer.run_once()
            async with session_maker() as session:
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type LIKE "
                            "'src.modules.gamification.domain.events:%' "
                            "AND preparation_status <> 'PREPARED'"
                        )
                    )
                    == 0
                )
        finally:
            await redis_client.aclose()

    asyncio.run(scenario())


# [v2] Rest & Recovery for streak - disabled for MVP
# @pytest.mark.e2e
# def test_planned_rest_api_enforces_rules_and_protects_rest_days(
#     gamification_containers: ContainerEndpoints,
# ) -> None:
#     session_maker = _configure(gamification_containers)
#
#     async def scenario() -> None:
#         await _bootstrap_service(session_maker).seed_required_data()
#         app.dependency_overrides[get_session_maker] = lambda: session_maker
#         service = _service(session_maker)
#         user_id = identity_domain.UserId(uuid4())
#         now = datetime.now(UTC)
#         through = _maintenance_through(now)
#         await service.ensure_profile(
#             user_id=gamification_domain.UserId(user_id),
#             at=gamification_domain.streak_day_start_utc(through),
#         )
#         await _process_session(
#             service,
#             _completed_session(user_id=user_id, day=through, minutes=20),
#         )
#         await service.run_maintenance(at=now, batch_size=20)
#
#         token = _access_token(user_id)
#         today = gamification_domain.streak_date(now)
#         start_date = today + timedelta(days=2)
#         end_date = start_date + timedelta(days=1)
#         try:
#             async with AsyncClient(
#                 transport=ASGITransport(app=app), base_url="http://testserver"
#             ) as client:
#                 too_soon = await client.post(
#                     "/v1/gamification/rests",
#                     headers={"Authorization": f"Bearer {token}"},
#                     json={"start_date": str(today), "end_date": str(today)},
#                 )
#                 assert too_soon.status_code == 409
#
#                 scheduled = await client.post(
#                     "/v1/gamification/rests",
#                     headers={"Authorization": f"Bearer {token}"},
#                     json={
#                         "start_date": str(start_date),
#                         "end_date": str(end_date),
#                     },
#                 )
#                 assert scheduled.status_code == 201
#                 rest_id = scheduled.json()["data"]["rest_id"]
#
#                 duplicate = await client.post(
#                     "/v1/gamification/rests",
#                     headers={"Authorization": f"Bearer {token}"},
#                     json={
#                         "start_date": str(start_date),
#                         "end_date": str(end_date),
#                     },
#                 )
#                 assert duplicate.status_code == 409
#
#                 gap_days = tuple(
#                     through + timedelta(days=offset)
#                     for offset in range(1, (start_date - through).days)
#                 )
#                 for gap_day in gap_days:
#                     await _process_session(
#                         service,
#                         _completed_session(user_id=user_id, day=gap_day, minutes=20),
#                     )
#
#                 after_rest = gamification_domain.streak_day_start_utc(
#                     end_date + timedelta(days=1)
#                 ) + timedelta(minutes=ENVS.GAMIFICATION.FINALIZATION_GRACE_MINUTES)
#                 await service.run_maintenance(at=after_rest, batch_size=20)
#
#                 response = await client.get(
#                     "/v1/gamification/me",
#                     headers={"Authorization": f"Bearer {token}"},
#                 )
#                 assert response.status_code == 200
#                 payload = response.json()["data"]
#                 assert payload["streak_days"] == 1 + len(gap_days)
#                 assert payload["frozen_days"] == ENVS.GAMIFICATION.MAX_FROZEN_DAYS
#                 assert payload["rest"] is None
#
#             async with session_maker() as session:
#                 status_value = await session.scalar(
#                     text(
#                         "SELECT status::text FROM gamification_rests "
#                         "WHERE id = :rest_id"
#                     ),
#                     {"rest_id": rest_id},
#                 )
#                 assert status_value == "COMPLETED"
#         finally:
#             app.dependency_overrides.clear()
#
#     asyncio.run(scenario())


# [v2] Rest & Recovery for streak - disabled for MVP
# @pytest.mark.e2e
# def test_recovery_api_counts_distinct_qualifying_sessions_and_expires_offers(
#     gamification_containers: ContainerEndpoints,
# ) -> None:
#     session_maker = _configure(gamification_containers)
#
#     async def scenario() -> None:
#         await _bootstrap_service(session_maker).seed_required_data()
#         app.dependency_overrides[get_session_maker] = lambda: session_maker
#         service = _service(session_maker)
#         now = datetime.now(UTC)
#         through = _maintenance_through(now)
#         user_id = identity_domain.UserId(uuid4())
#         qualifying_day = through - timedelta(days=3)
#         await service.ensure_profile(
#             user_id=gamification_domain.UserId(user_id),
#             at=gamification_domain.streak_day_start_utc(qualifying_day),
#         )
#         await _process_session(
#             service,
#             _completed_session(user_id=user_id, day=qualifying_day, minutes=20),
#         )
#         await service.run_maintenance(at=now, batch_size=20)
#         offered = await service.get_profile(user_id=gamification_domain.UserId(user_id))
#         assert offered.streak_days == 0
#         assert offered.frozen_days == 0
#         assert offered.recovery is not None
#         assert offered.recovery.status is gamification_domain.RecoveryStatus.OFFERED
#         challenge_id = offered.recovery.challenge_id
#
#         token = _access_token(user_id)
#         try:
#             async with AsyncClient(
#                 transport=ASGITransport(app=app), base_url="http://testserver"
#             ) as client:
#                 missing = await client.post(
#                     f"/v1/gamification/recovery-challenges/{uuid4()}/accept",
#                     headers={"Authorization": f"Bearer {token}"},
#                 )
#                 assert missing.status_code == 404
#
#                 accepted = await client.post(
#                     f"/v1/gamification/recovery-challenges/{challenge_id}/accept",
#                     headers={"Authorization": f"Bearer {token}"},
#                 )
#                 assert accepted.status_code == 200
#
#             accepted_profile = await service.get_profile(
#                 user_id=gamification_domain.UserId(user_id)
#             )
#             assert accepted_profile.recovery is not None
#             assert accepted_profile.recovery.completion_deadline is not None
#             accepted_at = accepted_profile.recovery.completion_deadline - timedelta(
#                 days=7
#             )
#             late_completed_at = accepted_at + timedelta(minutes=1)
#             late_day = gamification_domain.streak_date(late_completed_at)
#             await service.run_maintenance(
#                 at=gamification_domain.streak_day_start_utc(
#                     late_day + timedelta(days=1)
#                 )
#                 + timedelta(minutes=ENVS.GAMIFICATION.FINALIZATION_GRACE_MINUTES),
#                 batch_size=20,
#             )
#             late_recovery_session = study_domain.StudySessionCompleted(
#                 session_id=study_domain.SessionId(uuid4()),
#                 room_id=study_domain.RoomId(uuid4()),
#                 user_id=study_domain.UserId(user_id),
#                 started_at=late_completed_at - timedelta(minutes=120),
#                 completed_at=late_completed_at,
#                 occurred_at=late_completed_at,
#             )
#             await _process_session(service, late_recovery_session)
#             after_late_delivery = await service.get_profile(
#                 user_id=gamification_domain.UserId(user_id)
#             )
#             assert after_late_delivery.recovery is not None
#             assert after_late_delivery.recovery.progress == 0
#
#             completion_anchor = gamification_domain.streak_day_start_utc(
#                 late_day + timedelta(days=1)
#             ) + timedelta(hours=1)
#
#             def recovery_session(
#                 *, minutes: int, offset: int, session_id: study_domain.SessionId
#             ) -> study_domain.StudySessionCompleted:
#                 completed_at = completion_anchor + timedelta(hours=offset)
#                 return study_domain.StudySessionCompleted(
#                     session_id=session_id,
#                     room_id=study_domain.RoomId(uuid4()),
#                     user_id=study_domain.UserId(user_id),
#                     started_at=completed_at - timedelta(minutes=minutes),
#                     completed_at=completed_at,
#                     occurred_at=completed_at,
#                 )
#
#             short = recovery_session(
#                 minutes=119, offset=1, session_id=study_domain.SessionId(uuid4())
#             )
#             first_id = study_domain.SessionId(uuid4())
#             first = recovery_session(minutes=120, offset=2, session_id=first_id)
#             duplicate_first = recovery_session(
#                 minutes=120, offset=2, session_id=first_id
#             )
#             second = recovery_session(
#                 minutes=120, offset=3, session_id=study_domain.SessionId(uuid4())
#             )
#             third = recovery_session(
#                 minutes=120, offset=4, session_id=study_domain.SessionId(uuid4())
#             )
#
#             await _process_session(service, short)
#             await _process_session(service, first)
#             await _process_session(service, duplicate_first, event_id=uuid4())
#             active = await service.get_profile(
#                 user_id=gamification_domain.UserId(user_id)
#             )
#             assert active.recovery is not None
#             assert active.recovery.progress == 1
#
#             await _process_session(service, second)
#             await _process_session(service, third)
#             recovered = await service.get_profile(
#                 user_id=gamification_domain.UserId(user_id)
#             )
#             assert recovered.streak_days == 1
#             assert recovered.recovery is None
#             async with session_maker() as session:
#                 assert (
#                     await session.scalar(
#                         text(
#                             "SELECT count(*) FROM gamification_recovery_sessions "
#                             "WHERE challenge_id = :challenge_id"
#                         ),
#                         {"challenge_id": challenge_id},
#                     )
#                     == 3
#                 )
#                 assert (
#                     await session.scalar(
#                         text(
#                             "SELECT count(*) FROM gamification_xp_transactions "
#                             "WHERE user_id = :user_id"
#                         ),
#                         {"user_id": user_id},
#                     )
#                     == 6
#                 )
#
#             expiring_user_id = identity_domain.UserId(uuid4())
#             await service.ensure_profile(
#                 user_id=gamification_domain.UserId(expiring_user_id),
#                 at=gamification_domain.streak_day_start_utc(qualifying_day),
#             )
#             await _process_session(
#                 service,
#                 _completed_session(
#                     user_id=expiring_user_id, day=qualifying_day, minutes=20
#                 ),
#             )
#             await service.run_maintenance(at=now, batch_size=20)
#             expiring = await service.get_profile(
#                 user_id=gamification_domain.UserId(expiring_user_id)
#             )
#             assert expiring.recovery is not None
#             await service.run_maintenance(
#                 at=expiring.recovery.acceptance_deadline + timedelta(days=2),
#                 batch_size=20,
#             )
#             expired = await service.get_profile(
#                 user_id=gamification_domain.UserId(expiring_user_id)
#             )
#             assert expired.streak_days == 0
#             assert expired.recovery is None
#             async with session_maker() as session:
#                 status_value = await session.scalar(
#                     text(
#                         "SELECT status::text FROM gamification_recoveries "
#                         "WHERE user_id = :user_id"
#                     ),
#                     {"user_id": expiring_user_id},
#                 )
#                 assert status_value == "EXPIRED"
#         finally:
#             app.dependency_overrides.clear()
#
#     asyncio.run(scenario())


@pytest.mark.e2e
def test_counselor_gamification_e2e_profile_and_achievements(
    gamification_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(gamification_containers)

    async def scenario() -> None:
        load_handler_modules()
        await _bootstrap_service(session_maker).seed_required_data()

        counselor_id = identity_domain.UserId(uuid4())
        student_id = identity_domain.UserId(uuid4())

        outbox = OutboxWriter(PostgresEventRepo())
        async with session_maker.begin() as session:
            await outbox.write(
                session=session,
                events=[
                    identity_domain.UserActivated(
                        user_id=counselor_id,
                        role=identity_domain.PlatformRole.COUNSELOR,
                        occurred_at=datetime.now(UTC),
                    )
                ],
                schema_version=1,
            )

        redis = Redis(
            host=ENVS.REDIS.HOST, port=int(ENVS.REDIS.PORT), decode_responses=False
        )
        try:
            consumer = _consumer(session_maker, redis)
            await consumer.run_once()

            app.dependency_overrides[get_session_maker] = lambda: session_maker
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                token = _access_token(
                    counselor_id, role=identity_domain.PlatformRole.COUNSELOR
                )
                headers = {"Authorization": f"Bearer {token}"}

                # 1. Initial counselor progress
                response = await client.get(
                    "/v1/gamification/me/progress", headers=headers
                )
                assert response.status_code == 200
                data = response.json()["data"]
                assert data["current_xp"] == 0
                assert data["current_level"] == 1
                assert data["current_streak_days"] is None
                assert data["longest_streak_days"] is None
                assert data["remained_frozen_days"] is None
                assert data["total_study_minutes"] is None
                assert data["current_student_count"] == 0
                assert data["peak_student_count"] == 0
                assert data["next_level"] == 2
                assert data["required_xp_for_next_level"] == 25
                assert data["registered_at"] is not None

                # Target user progress
                user_prog = await client.get(
                    f"/v1/gamification/users/{counselor_id}/progress", headers=headers
                )
                assert user_prog.status_code == 200
                assert (
                    user_prog.json()["data"]["role"]
                    == gamification_domain.GamificationRole.COUNSELOR
                )
                assert user_prog.json()["data"]["total_study_minutes"] is None
                assert user_prog.json()["data"]["registered_at"] is not None

                # Target user achievements
                user_ach = await client.get(
                    f"/v1/gamification/users/{counselor_id}/achievements",
                    headers=headers,
                )
                assert user_ach.status_code == 200
                assert (
                    user_ach.json()["data"]["role"]
                    == gamification_domain.GamificationRole.COUNSELOR
                )

                # Counselor streaks should be 403 Forbidden
                streaks_res = await client.get(
                    "/v1/gamification/me/streaks?from_date=2026-08-01&to_date=2026-08-05",
                    headers=headers,
                )
                assert streaks_res.status_code == 403

                # Target user streaks for non-student should be 404 Not Found
                user_streaks_res = await client.get(
                    f"/v1/gamification/users/{counselor_id}/streaks?from_date=2026-08-01&to_date=2026-08-05",
                    headers=headers,
                )
                assert user_streaks_res.status_code == 404

                # Achievements must only include REFERRALS and STUDENTS
                ach_resp = await client.get(
                    "/v1/gamification/me/achievements", headers=headers
                )
                assert ach_resp.status_code == 200
                ach_data = ach_resp.json()["data"]
                achievement_codes = [item["code"] for item in ach_data["achievements"]]
                assert set(achievement_codes) == {
                    gamification_domain.AchievementCode.REFERRALS,
                    gamification_domain.AchievementCode.STUDENTS,
                }
                assert (
                    gamification_domain.AchievementCode.CONSISTENCY
                    not in achievement_codes
                )

                # 2. Check /me/xp endpoint
                xp_resp = await client.get("/v1/gamification/me/xp", headers=headers)
                assert xp_resp.status_code == 200
                xp_data = xp_resp.json()["data"]
                assert xp_data["current_xp"] == 0
                assert xp_data["current_level"] == 1
                assert xp_data["next_level"] == 2
                assert xp_data["required_xp_for_next_level"] == 25

                # 3. Accept student invitation event
                invitation_id = counselor_relations_domain.InvitationId(uuid4())
                async with session_maker.begin() as session:
                    await outbox.write(
                        session=session,
                        events=[
                            counselor_relations_domain.StudentInvitationAccepted(
                                invitation_id=invitation_id,
                                counselor_id=counselor_relations_domain.CounselorId(
                                    counselor_id
                                ),
                                student_id=counselor_relations_domain.StudentId(
                                    student_id
                                ),
                                occurred_at=datetime.now(UTC),
                            )
                        ],
                        schema_version=1,
                    )

                await consumer.run_once()

                # Counselor should now have 1 assigned student, 50 XP (STUDENTS L1 earned)
                # 50 XP reaches Level 3 for counselor!
                response = await client.get(
                    "/v1/gamification/me/progress", headers=headers
                )
                assert response.status_code == 200
                data = response.json()["data"]
                assert data["current_xp"] == 50
                assert data["current_level"] == 3
                assert data["current_student_count"] == 1
                assert data["peak_student_count"] == 1
                assert data["total_study_minutes"] is None
                assert data["next_level"] == 4
                assert data["required_xp_for_next_level"] == 150

                ach_resp = await client.get(
                    "/v1/gamification/me/achievements", headers=headers
                )
                assert ach_resp.status_code == 200
                students_ach = next(
                    item
                    for item in ach_resp.json()["data"]["achievements"]
                    if item["code"] == gamification_domain.AchievementCode.STUDENTS
                )
                assert students_ach["progress"] == 1
                assert students_ach["current"]["level"] == 1
                assert students_ach["next"]["level"] == 2
                assert students_ach["next"]["required_progress"] == 5

                # 4. Disconnect student: current_student_count decrements to 0, peak_student_count remains 1
                async with session_maker.begin() as session:
                    await outbox.write(
                        session=session,
                        events=[
                            counselor_relations_domain.CounselorRelationDisconnected(
                                invitation_id=invitation_id,
                                counselor_id=counselor_relations_domain.CounselorId(
                                    counselor_id
                                ),
                                student_id=counselor_relations_domain.StudentId(
                                    student_id
                                ),
                                disconnected_by=counselor_id,
                                occurred_at=datetime.now(UTC),
                            )
                        ],
                        schema_version=1,
                    )

                await consumer.run_once()

                disc_resp = await client.get(
                    "/v1/gamification/me/progress", headers=headers
                )
                assert disc_resp.status_code == 200
                disc_data = disc_resp.json()["data"]
                assert disc_data["current_student_count"] == 0
                assert disc_data["peak_student_count"] == 1
                assert disc_data["current_xp"] == 50
                assert disc_data["current_level"] == 3

                # 5. Study session for counselor does NOT grant XP or advance streak
                async with session_maker.begin() as session:
                    await outbox.write(
                        session=session,
                        events=[
                            study_domain.StudySessionCompleted(
                                session_id=study_domain.SessionId(uuid4()),
                                room_id=study_domain.RoomId(uuid4()),
                                user_id=study_domain.UserId(counselor_id),
                                started_at=datetime.now(UTC) - timedelta(hours=2),
                                completed_at=datetime.now(UTC),
                                occurred_at=datetime.now(UTC),
                            )
                        ],
                        schema_version=1,
                    )

                await consumer.run_once()

                # Verify XP and streak did not change
                response = await client.get(
                    "/v1/gamification/me/progress", headers=headers
                )
                data = response.json()["data"]
                assert data["current_xp"] == 50
                assert data["current_streak_days"] is None
                assert data["current_student_count"] == 0
                assert data["peak_student_count"] == 1
        finally:
            app.dependency_overrides.clear()
            await redis.aclose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_exam_analysis_completed_e2e_xp_and_streak(
    gamification_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(gamification_containers)

    async def scenario() -> None:
        load_handler_modules()
        await _bootstrap_service(session_maker).seed_required_data()
        redis = Redis(
            host=gamification_containers.redis_host,
            port=gamification_containers.redis_port,
            decode_responses=True,
        )
        consumer = _consumer(session_maker, redis)
        outbox = OutboxWriter(PostgresEventRepo())

        app.dependency_overrides[get_session_maker] = lambda: session_maker
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            try:
                # 1. Activate a student
                student_id = identity_domain.UserId(uuid4())
                student_token = _access_token(
                    user_id=student_id,
                    role=identity_domain.PlatformRole.USER,
                )
                headers = {"Authorization": f"Bearer {student_token}"}
                now = datetime.now(UTC)

                async with session_maker.begin() as session:
                    await outbox.write(
                        session=session,
                        events=[
                            identity_domain.UserActivated(
                                user_id=student_id,
                                role=identity_domain.PlatformRole.USER,
                                occurred_at=now - timedelta(hours=1),
                            )
                        ],
                        schema_version=1,
                    )

                await consumer.run_once()

                # Verify initial state: Level 1, 0 XP, 0 streak
                response = await client.get(
                    "/v1/gamification/me/progress", headers=headers
                )
                assert response.status_code == 200
                data = response.json()["data"]
                assert data["current_level"] == 1
                assert data["current_xp"] == 0
                assert data["current_streak_days"] == 0
                assert data["total_study_minutes"] == 0

                # 2. Student completes an exam analysis
                exam_analysis_id = exam_analysis_domain.ExamAnalysisId(uuid4())
                async with session_maker.begin() as session:
                    await outbox.write(
                        session=session,
                        events=[
                            exam_analysis_domain.ExamAnalysisCompleted(
                                exam_analysis_id=exam_analysis_id,
                                student_id=exam_analysis_domain.UserId(student_id),
                                scheduled_exam_id=exam_analysis_domain.ScheduledExamId(
                                    uuid4()
                                ),
                                provider=exam_analysis_domain.ExamProvider.MAZE,
                                curriculum_id=exam_analysis_domain.CurriculumId(
                                    uuid4()
                                ),
                                exam_season_id=exam_analysis_domain.ExamSeasonId(
                                    uuid4()
                                ),
                                exam_title="Test Exam",
                                exam_date=now.date(),
                                occurred_at=now,
                            )
                        ],
                        schema_version=1,
                    )

                await consumer.run_once()

                # Verify: 50 XP granted, reached Level 2 (starts at 50 XP), streak advanced to 1
                response = await client.get(
                    "/v1/gamification/me/progress", headers=headers
                )
                assert response.status_code == 200
                data = response.json()["data"]
                assert data["current_xp"] == 50
                assert data["current_level"] == 2
                assert data["current_streak_days"] == 1
                assert data["longest_streak_days"] == 1

                # 3. Idempotency check: Re-running consumer or duplicate event does not grant XP again
                await consumer.run_once()
                response = await client.get(
                    "/v1/gamification/me/progress", headers=headers
                )
                data = response.json()["data"]
                assert data["current_xp"] == 50
                assert data["current_streak_days"] == 1

                # 4. Counselor isolation: ExamAnalysisCompleted for counselor does NOT grant XP or streak
                counselor_id = identity_domain.UserId(uuid4())
                counselor_token = _access_token(
                    user_id=counselor_id,
                    role=identity_domain.PlatformRole.COUNSELOR,
                )
                counselor_headers = {"Authorization": f"Bearer {counselor_token}"}

                async with session_maker.begin() as session:
                    await outbox.write(
                        session=session,
                        events=[
                            identity_domain.UserActivated(
                                user_id=counselor_id,
                                role=identity_domain.PlatformRole.COUNSELOR,
                                occurred_at=now - timedelta(hours=1),
                            )
                        ],
                        schema_version=1,
                    )

                await consumer.run_once()

                # Counselor completes exam analysis (invalid role)
                counselor_analysis_id = exam_analysis_domain.ExamAnalysisId(uuid4())
                async with session_maker.begin() as session:
                    await outbox.write(
                        session=session,
                        events=[
                            exam_analysis_domain.ExamAnalysisCompleted(
                                exam_analysis_id=counselor_analysis_id,
                                student_id=exam_analysis_domain.UserId(counselor_id),
                                scheduled_exam_id=exam_analysis_domain.ScheduledExamId(
                                    uuid4()
                                ),
                                provider=exam_analysis_domain.ExamProvider.MAZE,
                                curriculum_id=exam_analysis_domain.CurriculumId(
                                    uuid4()
                                ),
                                exam_season_id=exam_analysis_domain.ExamSeasonId(
                                    uuid4()
                                ),
                                exam_title="Test Exam",
                                exam_date=now.date(),
                                occurred_at=now,
                            )
                        ],
                        schema_version=1,
                    )

                await consumer.run_once()

                c_response = await client.get(
                    "/v1/gamification/me/progress", headers=counselor_headers
                )
                c_data = c_response.json()["data"]
                assert c_data["current_xp"] == 0
                assert c_data["current_streak_days"] is None
                assert c_data["total_study_minutes"] is None
            finally:
                app.dependency_overrides.clear()
                await redis.aclose()

    asyncio.run(scenario())
