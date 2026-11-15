import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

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
from src.modules.gamification import domain as gamification_domain
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.ranking import application as ranking_application
from src.modules.ranking import domain as ranking_domain
from src.modules.ranking.entrypoint.api.v1.dependencies import (
    get_ranking_query_service,
)
from src.modules.ranking.infra import PostgresRankingRepository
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
    ENVS.JWT.SECRET_KEY = "ranking-e2e-secret-at-least-32-bytes"

    async def _init_extensions() -> None:
        temp_engine = create_async_engine(ENVS.POSTGRESQL.get_url)
        async with temp_engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        await temp_engine.dispose()

    asyncio.run(_init_extensions())

    command.upgrade(Config("alembic.ini"), "head")
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _token(user_id: UUID, role: identity_domain.PlatformRole) -> str:
    return JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    ).create_access(TokenIdentity(user_id=identity_domain.UserId(user_id), role=role))


@pytest.mark.e2e
def test_out_of_order_projection_ranking_access_and_api(
    ranking_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(ranking_containers)
    room_id = study_domain.RoomId(uuid4())

    async def scenario() -> None:
        calculated_at = datetime(2026, 8, 17, 12, tzinfo=UTC)
        clock_value = [calculated_at]
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_ranking_query_service] = lambda: (
            ranking_application.RankingQueryService(
                repo=PostgresRankingRepository(),
                session_maker=session_maker,
                clock=lambda: clock_value[0],
            )
        )
        load_handler_modules()
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        consumer = EventConsumer(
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
        owner_id = study_domain.UserId(uuid4())
        student_user = study_domain.UserId(uuid4())
        tied_user_a = study_domain.UserId(uuid4())
        tied_user_b = study_domain.UserId(uuid4())
        zero_user = study_domain.UserId(uuid4())
        outsider_id = uuid4()
        admin_id = uuid4()
        room_created_at = datetime(2026, 7, 25, 19, tzinfo=UTC)
        initial_join = datetime(2026, 8, 15, 8, tzinfo=UTC)
        left_at = datetime(2026, 8, 16, 7, tzinfo=UTC)
        rejoined_at = datetime(2026, 8, 16, 8, tzinfo=UTC)

        room_created = study_domain.StudyRoomCreated(
            room_id=room_id, owner_id=owner_id, occurred_at=room_created_at
        )
        student_join = study_domain.UserJoinedStudyRoom(
            room_id=room_id,
            user_id=student_user,
            occurred_at=room_created_at + timedelta(minutes=1),
        )
        initial_join_event = study_domain.UserJoinedStudyRoom(
            room_id=room_id, user_id=tied_user_a, occurred_at=initial_join
        )
        leave_event = study_domain.UserLeftStudyRoom(
            room_id=room_id, user_id=tied_user_a, occurred_at=left_at
        )
        rejoin_event = study_domain.UserJoinedStudyRoom(
            room_id=room_id, user_id=tied_user_a, occurred_at=rejoined_at
        )
        tied_b_join = study_domain.UserJoinedStudyRoom(
            room_id=room_id,
            user_id=tied_user_b,
            occurred_at=room_created_at + timedelta(minutes=5),
        )
        zero_join = study_domain.UserJoinedStudyRoom(
            room_id=room_id,
            user_id=zero_user,
            occurred_at=room_created_at + timedelta(minutes=10),
        )
        student_boundary_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=student_user,
            started_at=datetime(2026, 8, 14, 20, tzinfo=UTC),
            completed_at=datetime(2026, 8, 14, 21, 30, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 14, 21, 30, tzinfo=UTC),
        )
        old_cycle_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=tied_user_a,
            started_at=datetime(2026, 8, 15, 9, tzinfo=UTC),
            completed_at=datetime(2026, 8, 15, 10, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 15, 10, tzinfo=UTC),
        )
        tied_a_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=tied_user_a,
            started_at=datetime(2026, 8, 16, 9, tzinfo=UTC),
            completed_at=datetime(2026, 8, 16, 11, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 16, 11, tzinfo=UTC),
        )
        tied_b_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=tied_user_b,
            started_at=datetime(2026, 8, 16, 9, tzinfo=UTC),
            completed_at=datetime(2026, 8, 16, 11, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 16, 11, tzinfo=UTC),
        )
        student_two_weeks_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=student_user,
            started_at=datetime(2026, 8, 2, 9, tzinfo=UTC),
            completed_at=datetime(2026, 8, 2, 11, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 2, 11, tzinfo=UTC),
        )
        student_previous_week_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=student_user,
            started_at=datetime(2026, 8, 9, 9, tzinfo=UTC),
            completed_at=datetime(2026, 8, 9, 11, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 9, 11, tzinfo=UTC),
        )
        tied_b_two_weeks_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=tied_user_b,
            started_at=datetime(2026, 8, 2, 9, tzinfo=UTC),
            completed_at=datetime(2026, 8, 2, 9, 30, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 2, 9, 30, tzinfo=UTC),
        )
        tied_b_previous_week_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=tied_user_b,
            started_at=datetime(2026, 8, 9, 9, tzinfo=UTC),
            completed_at=datetime(2026, 8, 9, 10, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 9, 10, tzinfo=UTC),
        )
        tied_b_after_cutoff_session = study_domain.StudySessionCompleted(
            session_id=study_domain.SessionId(uuid4()),
            room_id=room_id,
            user_id=tied_user_b,
            started_at=datetime(2026, 8, 11, 9, tzinfo=UTC),
            completed_at=datetime(2026, 8, 11, 19, tzinfo=UTC),
            occurred_at=datetime(2026, 8, 11, 19, tzinfo=UTC),
        )
        streak_events = (
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(student_user),
                day=date(2026, 8, 1),
                streak_days=1,
                occurred_at=datetime(2026, 8, 1, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(student_user),
                day=date(2026, 8, 2),
                streak_days=2,
                occurred_at=datetime(2026, 8, 2, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(student_user),
                day=date(2026, 8, 8),
                streak_days=1,
                occurred_at=datetime(2026, 8, 8, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(student_user),
                day=date(2026, 8, 9),
                streak_days=2,
                occurred_at=datetime(2026, 8, 9, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(tied_user_b),
                day=date(2026, 8, 2),
                streak_days=1,
                occurred_at=datetime(2026, 8, 2, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(tied_user_b),
                day=date(2026, 8, 9),
                streak_days=1,
                occurred_at=datetime(2026, 8, 9, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(student_user),
                day=date(2026, 8, 14),
                streak_days=1,
                occurred_at=datetime(2026, 8, 14, 19, 30, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(tied_user_a),
                day=date(2026, 8, 15),
                streak_days=2,
                occurred_at=datetime(2026, 8, 15, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(tied_user_a),
                day=date(2026, 8, 16),
                streak_days=3,
                occurred_at=datetime(2026, 8, 16, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(tied_user_a),
                day=date(2026, 8, 17),
                streak_days=4,
                occurred_at=datetime(2026, 8, 17, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(tied_user_b),
                day=date(2026, 8, 15),
                streak_days=2,
                occurred_at=datetime(2026, 8, 15, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(tied_user_b),
                day=date(2026, 8, 16),
                streak_days=3,
                occurred_at=datetime(2026, 8, 16, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(student_user),
                day=date(2026, 8, 15),
                streak_days=2,
                occurred_at=datetime(2026, 8, 15, 10, tzinfo=UTC),
            ),
            gamification_domain.StreakAdvanced(
                user_id=gamification_domain.UserId(tied_user_b),
                day=date(2026, 8, 11),
                streak_days=2,
                occurred_at=datetime(2026, 8, 11, 10, tzinfo=UTC),
            ),
        )
        activations = tuple(
            identity_domain.UserActivated(
                user_id=identity_domain.UserId(user_id),
                occurred_at=room_created_at - timedelta(days=1),
            )
            for user_id in (owner_id, student_user, tied_user_a, tied_user_b)
        )
        # Delivery order intentionally disagrees with membership occurrence order.
        events = (
            *activations,
            *streak_events,
            student_join,
            rejoin_event,
            leave_event,
            initial_join_event,
            tied_b_join,
            zero_join,
            student_boundary_session,
            old_cycle_session,
            tied_a_session,
            tied_b_session,
            student_two_weeks_session,
            student_previous_week_session,
            tied_b_two_weeks_session,
            tied_b_previous_week_session,
            tied_b_after_cutoff_session,
            room_created,
        )
        writer = OutboxWriter(PostgresEventRepo())
        async with session_maker.begin() as session:
            await writer.write(session=session, events=events, schema_version=1)
        result = await consumer.run_once()
        assert result.completed_deliveries >= len(events)

        # Direct redelivery must be absorbed by the durable receipt.
        await ranking_application.RankingProjectionService(
            repo=PostgresRankingRepository(), session_maker=session_maker
        ).project_study_session(
            event_id=tied_a_session.event_id,
            session_id=ranking_domain.SessionId(tied_a_session.session_id),
            room_id=ranking_domain.RoomId(room_id),
            user_id=ranking_domain.UserId(tied_user_a),
            started_at=tied_a_session.started_at,
            completed_at=tied_a_session.completed_at,
        )
        await ranking_application.RankingProjectionService(
            repo=PostgresRankingRepository(), session_maker=session_maker
        ).project_streak_advanced(
            event_id=streak_events[8].event_id,
            user_id=ranking_domain.UserId(tied_user_a),
            activity_date=streak_events[8].day,
            streak_days=streak_events[8].streak_days,
        )

        member_token = _token(UUID(str(tied_user_a)), identity_domain.PlatformRole.USER)
        student_token = _token(
            UUID(str(student_user)), identity_domain.PlatformRole.USER
        )
        owner_token = _token(
            UUID(str(owner_id)), identity_domain.PlatformRole.COUNSELOR
        )
        outsider_token = _token(outsider_id, identity_domain.PlatformRole.USER)
        admin_token = _token(admin_id, identity_domain.PlatformRole.ADMIN)
        path = f"/v1/ranking/rooms/{room_id}/leaderboards/overall-study-time"
        progression_path = f"/v1/ranking/rooms/{room_id}/leaderboards/progression"
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                first = await client.get(
                    path,
                    params={"limit": 2},
                    headers={"Authorization": f"Bearer {member_token}"},
                )
                anonymous = await client.get(
                    path,
                    params={"limit": 2},
                )
                outsider = await client.get(
                    path,
                    headers={"Authorization": f"Bearer {outsider_token}"},
                )
                assert first.status_code == 200
                assert anonymous.status_code == 200
                assert outsider.status_code == 200
                assert "current_user_context" not in anonymous.json()["data"]
                first_data = first.json()["data"]
                assert first_data["timezone"] == "Asia/Tehran"
                assert first_data["score_unit"] == "seconds"
                assert first_data["week_start"].endswith("+03:30")
                assert [item["score"] for item in first_data["items"]] == [
                    7200,
                    7200,
                ], first_data
                assert [item["rank"] for item in first_data["items"]] == [1, 1]
                assert "leaderboard" not in first_data
                assert "period_start" not in first_data
                assert "period_end" not in first_data
                assert "previous_period_top" not in first_data
                assert "next_cursor" not in first_data
                assert first_data["current_user_context"] is None
                assert len(first_data["previous_week_top"]["items"]) == 2
                assert first_data["previous_week_top"]["items"][0]["score"] == 39600

                zero_member = await client.get(
                    path,
                    params={"limit": 2},
                    headers={
                        "Authorization": f"Bearer {_token(UUID(str(zero_user)), identity_domain.PlatformRole.USER)}"
                    },
                )
                assert zero_member.status_code == 200
                zero_context = zero_member.json()["data"]["current_user_context"]
                assert zero_context["upper"]["rank"] == 3
                assert zero_context["current"]["rank"] == 4
                assert zero_context["lower"] is None

                progression = await client.get(
                    progression_path,
                    headers={"Authorization": f"Bearer {member_token}"},
                )
                anonymous_progression = await client.get(progression_path)
                assert progression.status_code == 200
                assert anonymous_progression.status_code == 200
                assert (
                    "current_user_context" not in anonymous_progression.json()["data"]
                )
                progression_data: dict[str, Any] = progression.json()["data"]
                assert progression_data["score_unit"] == "percent"
                assert progression_data["items"] == [
                    {
                        "rank": 1,
                        "user_id": str(tied_user_b),
                        "score": 50,
                    },
                    {
                        "rank": 2,
                        "user_id": str(student_user),
                        "score": -50,
                    },
                ]
                assert progression_data["current_user_context"] is None
                assert progression_data["previous_week_top"]["items"] == [
                    {
                        "rank": 1,
                        "user_id": str(tied_user_b),
                        "score": 35,
                    }
                ]
                owner_progression = await client.get(
                    progression_path,
                    params={"limit": 1},
                    headers={"Authorization": f"Bearer {owner_token}"},
                )
                assert owner_progression.json()["data"]["current_user_context"] is None

                student_progression = await client.get(
                    progression_path,
                    params={"limit": 1},
                    headers={"Authorization": f"Bearer {student_token}"},
                )
                student_context = student_progression.json()["data"][
                    "current_user_context"
                ]
                assert student_context["upper"]["user_id"] == str(tied_user_b)
                assert student_context["current"] == {
                    "rank": 2,
                    "user_id": str(student_user),
                    "score": -50,
                }
                assert student_context["lower"] is None

                my_progression_path = (
                    f"/v1/ranking/rooms/{room_id}/leaderboards/progression/me"
                )
                unauthenticated = await client.get(my_progression_path)
                assert unauthenticated.status_code == 401

                outsider_progression = await client.get(
                    my_progression_path,
                    headers={"Authorization": f"Bearer {outsider_token}"},
                )
                assert outsider_progression.status_code == 200
                assert outsider_progression.json()["data"] == {"is_eligible": False}

                owner_my_progression = await client.get(
                    my_progression_path,
                    headers={"Authorization": f"Bearer {owner_token}"},
                )
                assert owner_my_progression.status_code == 200
                assert owner_my_progression.json()["data"] == {"is_eligible": False}

                student_my_progression = await client.get(
                    my_progression_path,
                    headers={"Authorization": f"Bearer {student_token}"},
                )
                assert student_my_progression.status_code == 200
                student_my_data: dict[str, Any] = student_my_progression.json()["data"]
                assert student_my_data["is_eligible"] is True
                assert student_my_data["progression_score"] == -50
                assert "current_study_time_seconds" in student_my_data
                assert "previous_study_time_seconds" in student_my_data
                assert "current_consistent_days" in student_my_data
                assert "previous_consistent_days" in student_my_data
                assert student_my_data["calculated_at"].endswith("+03:30")
                assert student_my_data["current_week_start"].endswith("+03:30")
                assert student_my_data["previous_week_start"].endswith("+03:30")

                invalid_optional_token = await client.get(
                    path,
                    headers={"Authorization": "Bearer invalid-token"},
                )
                assert invalid_optional_token.status_code == 401

                openapi = await client.get("/openapi.json")
                assert openapi.status_code == 200
                ranking_paths = (
                    "/v1/ranking/rooms/{room_id}/leaderboards/overall-study-time",
                    "/v1/ranking/rooms/{room_id}/leaderboards/progression",
                    "/v1/ranking/rooms/{room_id}/leaderboards/progression/me",
                )
                for operation_path in ranking_paths:
                    operation = openapi.json()["paths"][operation_path]["get"]
                    assert {"200", "401", "403", "404", "422"}.issubset(
                        operation["responses"]
                    )
                    assert "period" not in {
                        parameter["name"] for parameter in operation["parameters"]
                    }

                archived = study_domain.StudyRoomArchived(
                    room_id=room_id,
                    archived_by=owner_id,
                    occurred_at=calculated_at + timedelta(minutes=1),
                )
                async with session_maker.begin() as session:
                    await writer.write(
                        session=session, events=(archived,), schema_version=1
                    )
                await consumer.run_once()
                assert (
                    await client.get(
                        path,
                        headers={"Authorization": f"Bearer {member_token}"},
                    )
                ).status_code == 200
                archived_anonymous = await client.get(path)
                assert archived_anonymous.status_code == 200
                assert "current_user_context" not in archived_anonymous.json()["data"]

                deleted = study_domain.StudyRoomSoftDeleted(
                    room_id=room_id,
                    deleted_by=study_domain.UserId(admin_id),
                    occurred_at=calculated_at + timedelta(minutes=2),
                )
                async with session_maker.begin() as session:
                    await writer.write(
                        session=session, events=(deleted,), schema_version=1
                    )
                await consumer.run_once()
                assert (
                    await client.get(
                        path,
                        headers={"Authorization": f"Bearer {member_token}"},
                    )
                ).status_code == 403
                assert (await client.get(path)).status_code == 403
                assert (
                    await client.get(
                        path,
                        headers={"Authorization": f"Bearer {admin_token}"},
                    )
                ).status_code == 200

            async with session_maker() as session:
                assert (
                    await session.scalar(
                        text("SELECT count(*) FROM ranking_study_contributions")
                    )
                    == 9
                )
                assert await session.scalar(
                    text("SELECT count(*) FROM ranking_consistency_contributions")
                ) == len(streak_events)
                assert (
                    await session.scalar(
                        text("SELECT count(*) FROM ranking_leaderboards")
                    )
                    == 2
                )
                index_names = set(
                    (
                        await session.scalars(
                            text(
                                "SELECT indexname FROM pg_indexes "
                                "WHERE tablename IN "
                                "('ranking_room_members', "
                                "'ranking_study_contributions', "
                                "'ranking_consistency_contributions')"
                            )
                        )
                    ).all()
                )
                assert "ix_ranking_members_room_status" in index_names
                assert "ix_ranking_contributions_room_completed" in index_names
                assert "uq_ranking_consistency_user_date" in index_names
                await session.execute(text("SET LOCAL enable_seqscan = off"))
                member_plan = "\n".join(
                    (
                        await session.scalars(
                            text(
                                "EXPLAIN (ANALYZE, BUFFERS) "
                                "SELECT user_id FROM ranking_room_members "
                                "WHERE room_id = :room_id AND status = 'ACTIVE'"
                            ),
                            {"room_id": room_id},
                        )
                    ).all()
                )
                contribution_plan = "\n".join(
                    (
                        await session.scalars(
                            text(
                                "EXPLAIN (ANALYZE, BUFFERS) "
                                "SELECT session_id FROM ranking_study_contributions "
                                "WHERE room_id = :room_id "
                                "AND completed_at > :starts_at"
                            ),
                            {
                                "room_id": room_id,
                                "starts_at": datetime(2026, 8, 14, 20, 30, tzinfo=UTC),
                            },
                        )
                    ).all()
                )
                consistency_plan = "\n".join(
                    (
                        await session.scalars(
                            text(
                                "EXPLAIN (ANALYZE, BUFFERS) "
                                "SELECT source_event_id "
                                "FROM ranking_consistency_contributions "
                                "WHERE user_id = :user_id "
                                "AND activity_date >= :starts_on"
                            ),
                            {
                                "user_id": tied_user_a,
                                "starts_on": date(2026, 8, 15),
                            },
                        )
                    ).all()
                )
                assert "ix_ranking_members_room_status" in member_plan
                assert "ix_ranking_contributions_room_completed" in contribution_plan
                assert "uq_ranking_consistency_user_date" in consistency_plan
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())

    command.downgrade(Config("alembic.ini"), "9a8b7c6d5e4f")
    command.upgrade(Config("alembic.ini"), "head")

    async def verify_progression_backfill() -> None:
        verification_engine = create_async_engine(ENVS.POSTGRESQL.get_url)
        verification_session_maker = async_sessionmaker(
            verification_engine, expire_on_commit=False
        )
        try:
            async with verification_session_maker() as session:
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM ranking_leaderboards "
                            "WHERE room_id = :room_id AND kind = 'PROGRESSION'"
                        ),
                        {"room_id": room_id},
                    )
                    == 1
                )
        finally:
            await verification_engine.dispose()

    asyncio.run(verify_progression_backfill())
