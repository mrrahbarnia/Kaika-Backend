import asyncio
from uuid import UUID

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from uuid6 import uuid7

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.events import EventConsumer, OutboxWriter, RetryPolicy
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.learning_directory import domain as directory_domain
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import LearningDirectoryRepository
from src.shared.entrypoint.dependencies import get_redis_client, get_session_maker

from .support import ContainerEndpoints


def _configure(endpoints: ContainerEndpoints) -> async_sessionmaker[AsyncSession]:
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port
    ENVS.JWT.SECRET_KEY = "study-e2e-secret-at-least-32-bytes"

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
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
def test_study_api_history_membership_sessions_and_outbox(
    study_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(study_containers)

    async def scenario() -> None:
        await LearningDirectoryBootstrapService(
            repo=LearningDirectoryRepository(),
            session_maker=session_maker,
            outbox_writer=OutboxWriter(PostgresEventRepo()),
        ).reconcile()
        owner_id = uuid7()
        member_id = uuid7()
        outsider_id = uuid7()
        owner_headers = {
            "Authorization": f"Bearer {_token(owner_id, identity_domain.PlatformRole.USER)}"
        }
        member_headers = {
            "Authorization": f"Bearer {_token(member_id, identity_domain.PlatformRole.USER)}"
        }
        outsider_headers = {
            "Authorization": f"Bearer {_token(outsider_id, identity_domain.PlatformRole.USER)}"
        }
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client

        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                created = await client.post(
                    "/v1/study/rooms",
                    json={
                        "name": "Original unethical name",
                        "description": "Original description",
                        "visibility": "visible",
                        "join_policy": "open",
                        "capacity": None,
                    },
                    headers=owner_headers,
                )
                assert created.status_code == 201, created.text
                room_id = created.json()["data"]["room_id"]

                public_detail = await client.get(f"/v1/study/rooms/{room_id}")
                assert public_detail.status_code == 200
                assert public_detail.json()["data"]["name"] == "Original unethical name"

                edited = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={"name": "Ethical room", "description": None},
                    headers=owner_headers,
                )
                assert edited.status_code == 200, edited.text
                assert edited.json()["data"]["name"] == "Ethical room"
                assert edited.json()["data"]["description"] is None

                forbidden_edit = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={"name": "Hijacked"},
                    headers=outsider_headers,
                )
                assert forbidden_edit.status_code == 403

                first_edit, second_edit = await asyncio.gather(
                    client.patch(
                        f"/v1/study/rooms/{room_id}",
                        json={"description": "Revision A"},
                        headers=owner_headers,
                    ),
                    client.patch(
                        f"/v1/study/rooms/{room_id}",
                        json={"description": "Revision B"},
                        headers=owner_headers,
                    ),
                )
                assert first_edit.status_code == 200
                assert second_edit.status_code == 200

                latest = await client.get(f"/v1/study/rooms/{room_id}")
                latest_description = latest.json()["data"]["description"]
                assert latest_description in {"Revision A", "Revision B"}
                noop = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={"description": latest_description},
                    headers=owner_headers,
                )
                assert noop.status_code == 200

                joined = await client.post(
                    f"/v1/study/rooms/{room_id}/admissions",
                    json={},
                    headers=member_headers,
                )
                assert joined.status_code == 201
                assert joined.json()["data"]["status"] == "joined"

                too_small = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={"capacity": 1},
                    headers=owner_headers,
                )
                assert too_small.status_code == 409

                forbidden_remove = await client.delete(
                    f"/v1/study/rooms/{room_id}/memberships/{member_id}",
                    headers=outsider_headers,
                )
                assert forbidden_remove.status_code == 403
                removed = await client.delete(
                    f"/v1/study/rooms/{room_id}/memberships/{member_id}",
                    headers=owner_headers,
                )
                assert removed.status_code == 200

                reduced = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={"capacity": 1},
                    headers=owner_headers,
                )
                assert reduced.status_code == 200

                invalid_catalog = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={"catalog_id": str(uuid7())},
                    headers=owner_headers,
                )
                assert invalid_catalog.status_code == 404

                selected_catalog_id = directory_domain.CATALOG_ITEM_MANIFEST[
                    0
                ].item_id
                start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={"catalog_id": str(selected_catalog_id)},
                    headers=owner_headers,
                )
                assert start.status_code == 201, start.text
                session_id = start.json()["data"]["session_id"]
                active_session = await client.get(
                    "/v1/study/sessions/active", headers=owner_headers
                )
                assert active_session.status_code == 200
                assert active_session.json()["data"]["catalog_id"] == str(
                    selected_catalog_id
                )
                second_start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions", headers=owner_headers
                )
                assert second_start.status_code == 409
                completed = await client.post(
                    f"/v1/study/sessions/{session_id}/complete",
                    headers=owner_headers,
                )
                assert completed.status_code == 200
                assert completed.json()["data"]["session_id"] == session_id

                async with session_maker() as session:
                    completion_events = await session.scalar(
                        text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type LIKE '%StudySessionCompleted'"
                        )
                    )
                    assert completion_events == 1
                    assert (
                        await session.scalar(
                            text(
                                "SELECT catalog_id FROM study_sessions_v2 WHERE id = :id"
                            ),
                            {"id": UUID(session_id)},
                        )
                        == selected_catalog_id
                    )
                    assert await session.scalar(
                        text(
                            "SELECT payload->'data'->>'catalog_id' FROM outbox_events "
                            "WHERE event_type LIKE '%StudySessionCompleted'"
                        )
                    ) == str(selected_catalog_id)

                invalid_subject = await client.post(
                    f"/v1/study/sessions/{session_id}/reflection",
                    json={
                        "lesson_key": "mathematics",
                        "subject_keys": ["genetics"],
                    },
                    headers=owner_headers,
                )
                assert invalid_subject.status_code == 400

                reflected = await client.post(
                    f"/v1/study/sessions/{session_id}/reflection",
                    json={
                        "lesson_key": "mathematics",
                        "subject_keys": ["integral"],
                    },
                    headers=owner_headers,
                )
                assert reflected.status_code == 200, reflected.text
                reflection_data = reflected.json()["data"]
                reflection_id = reflection_data["reflection_id"]
                first_question = reflection_data["question_key"]

                reflected_retry = await client.post(
                    f"/v1/study/sessions/{session_id}/reflection",
                    json={
                        "lesson_key": "mathematics",
                        "subject_keys": ["integral"],
                    },
                    headers=owner_headers,
                )
                assert reflected_retry.status_code == 200
                assert reflected_retry.json()["data"] == reflection_data

                conflicting_reflection = await client.post(
                    f"/v1/study/sessions/{session_id}/reflection",
                    json={
                        "lesson_key": "physics",
                        "subject_keys": ["mechanics"],
                    },
                    headers=owner_headers,
                )
                assert conflicting_reflection.status_code == 409

                wrong_answer = (
                    "energized" if first_question == "mood_after_study" else "very_high"
                )
                valid_answer = (
                    "very_high" if first_question == "mood_after_study" else "energized"
                )
                second_valid_answer = (
                    "high" if first_question == "mood_after_study" else "tired"
                )
                invalid_answer = await client.post(
                    f"/v1/study/reflections/{reflection_id}/answer",
                    json={"answer_key": wrong_answer},
                    headers=owner_headers,
                )
                assert invalid_answer.status_code == 400
                forbidden_answer = await client.post(
                    f"/v1/study/reflections/{reflection_id}/answer",
                    json={"answer_key": valid_answer},
                    headers=outsider_headers,
                )
                assert forbidden_answer.status_code == 403
                answered = await client.post(
                    f"/v1/study/reflections/{reflection_id}/answer",
                    json={"answer_key": valid_answer},
                    headers=owner_headers,
                )
                assert answered.status_code == 200
                answered_retry = await client.post(
                    f"/v1/study/reflections/{reflection_id}/answer",
                    json={"answer_key": valid_answer},
                    headers=owner_headers,
                )
                assert answered_retry.status_code == 200
                conflicting_answer = await client.post(
                    f"/v1/study/reflections/{reflection_id}/answer",
                    json={"answer_key": second_valid_answer},
                    headers=owner_headers,
                )
                assert conflicting_answer.status_code == 409

                next_start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions", headers=owner_headers
                )
                assert next_start.status_code == 201
                next_session_id = next_start.json()["data"]["session_id"]
                next_complete = await client.post(
                    f"/v1/study/sessions/{next_session_id}/complete",
                    headers=owner_headers,
                )
                assert next_complete.status_code == 200
                next_reflection = await client.post(
                    f"/v1/study/sessions/{next_session_id}/reflection",
                    json={
                        "lesson_key": "mathematics",
                        "subject_keys": ["integral"],
                    },
                    headers=owner_headers,
                )
                assert next_reflection.status_code == 200
                assert next_reflection.json()["data"]["question_key"] != first_question

                archived = await client.post(
                    f"/v1/study/rooms/{room_id}/archive", headers=owner_headers
                )
                assert archived.status_code == 200
                immutable = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={"name": "Too late"},
                    headers=owner_headers,
                )
                assert immutable.status_code == 409

            async with session_maker() as session:
                history = (
                    await session.execute(
                        text(
                            "SELECT revision, name, description, capacity "
                            "FROM study_room_configuration_history "
                            "WHERE room_id = :room_id ORDER BY revision"
                        ),
                        {"room_id": UUID(room_id)},
                    )
                ).all()
                assert [row.revision for row in history] == [1, 2, 3, 4, 5]
                assert history[0].name == "Original unethical name"
                assert history[1].name == "Ethical room"
                assert history[-1].capacity == 1
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM study_room_memberships "
                            "WHERE room_id = :room_id AND user_id = :user_id "
                            "AND status = 'LEFT'"
                        ),
                        {"room_id": UUID(room_id), "user_id": member_id},
                    )
                    == 1
                )
                reflection_row = (
                    await session.execute(
                        text(
                            "SELECT lesson_key, question_key, answer_key "
                            "FROM study_session_reflections WHERE id = :reflection_id"
                        ),
                        {"reflection_id": UUID(reflection_id)},
                    )
                ).one()
                assert reflection_row.lesson_key == "mathematics"
                assert reflection_row.question_key == first_question
                assert reflection_row.answer_key == valid_answer
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM study_session_reflection_subjects "
                            "WHERE reflection_id = :reflection_id "
                            "AND subject_key = 'integral'"
                        ),
                        {"reflection_id": UUID(reflection_id)},
                    )
                    == 1
                )
                reflection_string_types = set(
                    (
                        await session.execute(
                            text(
                                "SELECT column_name, data_type "
                                "FROM information_schema.columns "
                                "WHERE table_name = 'study_session_reflections' "
                                "AND column_name IN "
                                "('lesson_key', 'question_key', 'answer_key')"
                            )
                        )
                    ).all()
                )
                assert reflection_string_types == {
                    ("lesson_key", "character varying"),
                    ("question_key", "character varying"),
                    ("answer_key", "character varying"),
                }
                cross_context_fks = await session.scalar(
                    text(
                        "SELECT count(*) FROM information_schema.table_constraints tc "
                        "JOIN information_schema.constraint_column_usage ccu "
                        "ON ccu.constraint_name = tc.constraint_name "
                        "WHERE tc.constraint_type = 'FOREIGN KEY' "
                        "AND tc.table_name LIKE 'study_%' "
                        "AND ccu.table_name = 'users'"
                    )
                )
                assert cross_context_fks == 0
                index_names = set(
                    (
                        await session.scalars(
                            text(
                                "SELECT indexname FROM pg_indexes "
                                "WHERE tablename LIKE 'study_%'"
                            )
                        )
                    ).all()
                )
                assert {
                    "ix_study_rooms_discovery",
                    "ix_study_rooms_name_trgm",
                    "ix_study_active_membership_page",
                    "ix_study_pending_request_page",
                    "ix_study_user_session_page",
                } <= index_names
                await session.execute(text("SET LOCAL enable_seqscan = off"))
                discovery_plan = "\n".join(
                    (
                        await session.scalars(
                            text(
                                "EXPLAIN (ANALYZE, BUFFERS) "
                                "SELECT id FROM study_rooms "
                                "WHERE status = 'ACTIVE' AND visibility = 'VISIBLE' "
                                "ORDER BY created_at DESC, id DESC LIMIT 20"
                            )
                        )
                    ).all()
                )
                name_plan = "\n".join(
                    (
                        await session.scalars(
                            text(
                                "EXPLAIN (ANALYZE, BUFFERS) "
                                "SELECT id FROM study_rooms "
                                "WHERE name ILIKE '%Ethical%'"
                            )
                        )
                    ).all()
                )
                assert "ix_study_rooms_discovery" in discovery_plan
                assert "ix_study_rooms_name_trgm" in name_plan

            load_handler_modules()
            consumer = EventConsumer(
                repo=PostgresEventRepo(),
                session_maker=session_maker,
                redis_client=redis_client,
                registry=DEFAULT_REGISTRY,
                batch_size=100,
                lease_seconds=30,
                retry_policy=RetryPolicy(
                    max_attempts=2,
                    base_delay_seconds=0.01,
                    backoff_multiplier=2,
                    max_delay_seconds=0.1,
                    jitter_ratio=0,
                ),
            )
            result = await consumer.run_once()
            assert result.dead_lettered_events == 0
            await consumer.run_once()
            async with session_maker() as session:
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM ranking_room_members "
                            "WHERE room_id = :room_id AND user_id = :user_id "
                            "AND status = 'LEFT'"
                        ),
                        {"room_id": UUID(room_id), "user_id": member_id},
                    )
                    == 1
                )
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
