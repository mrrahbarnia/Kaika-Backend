import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from uuid6 import uuid7

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.events import EventConsumer, RetryPolicy
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import (
    LearningDirectoryRepository,
    get_bundled_directory_manifests,
)
from src.shared.entrypoint.dependencies import get_redis_client, get_session_maker

from .support import ContainerEndpoints

DIRECTORY_MANIFESTS = get_bundled_directory_manifests()


def _configure(endpoints: ContainerEndpoints) -> async_sessionmaker[AsyncSession]:
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port
    ENVS.JWT.SECRET_KEY = "study-e2e-secret-at-least-32-bytes"

    async def _init_extensions() -> None:
        temp_engine = create_async_engine(ENVS.POSTGRESQL.get_url)
        async with temp_engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        await temp_engine.dispose()

    asyncio.run(_init_extensions())

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    # command.check(config)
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
        directory_bootstrap = LearningDirectoryBootstrapService(
            repo=LearningDirectoryRepository(),
            session_maker=session_maker,
        )
        await directory_bootstrap.seed_required_data()
        await directory_bootstrap.reconcile(
            catalog_manifest=DIRECTORY_MANIFESTS.catalog,
            instructor_manifest=DIRECTORY_MANIFESTS.instructors,
            resource_manifest=DIRECTORY_MANIFESTS.resources,
            academic_manifest=DIRECTORY_MANIFESTS.academic,
        )
        owner_id = uuid7()
        member_id = uuid7()
        outsider_id = uuid7()
        counselor_id = uuid7()
        admin_id = uuid7()
        owner_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(owner_id, identity_domain.PlatformRole.USER)}"
        }
        member_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(member_id, identity_domain.PlatformRole.USER)}"
        }
        outsider_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(outsider_id, identity_domain.PlatformRole.USER)}"
        }
        counselor_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(counselor_id, identity_domain.PlatformRole.COUNSELOR)}"
        }
        admin_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(admin_id, identity_domain.PlatformRole.ADMIN)}"
        }
        async with session_maker.begin() as session:
            curriculum_id = DIRECTORY_MANIFESTS.academic.curricula[0].curriculum_id
            now = datetime.now(UTC)
            await session.execute(
                sa.insert(AccountModel).values(
                    {
                        AccountModel.id: identity_domain.UserId(owner_id),
                        AccountModel.hashed_password: "dummy-password-hash",
                        AccountModel.phone_number: "+989121111111",
                        AccountModel.role: identity_domain.PlatformRole.USER,
                        AccountModel.status: identity_domain.AccountStatus.ACTIVE,
                        AccountModel.created_at: now,
                        AccountModel.updated_at: now,
                    }
                )
            )
            await session.execute(
                sa.insert(ProfileModel).values(
                    {
                        ProfileModel.user_id: identity_domain.UserId(owner_id),
                        ProfileModel.first_name: "Owner",
                        ProfileModel.last_name: "Student",
                        ProfileModel.avatar: None,
                        ProfileModel.curriculum_id: identity_domain.CurriculumId(
                            UUID(str(curriculum_id))
                        ),
                        ProfileModel.invitation_code: "OWNERSTUDENT",
                    }
                )
            )
            await session.execute(
                sa.insert(AccountModel).values(
                    {
                        AccountModel.id: identity_domain.UserId(counselor_id),
                        AccountModel.hashed_password: "dummy-password-hash",
                        AccountModel.phone_number: "+989122222222",
                        AccountModel.role: identity_domain.PlatformRole.COUNSELOR,
                        AccountModel.status: identity_domain.AccountStatus.ACTIVE,
                        AccountModel.created_at: now,
                        AccountModel.updated_at: now,
                    }
                )
            )
            await session.execute(
                sa.insert(ProfileModel).values(
                    {
                        ProfileModel.user_id: identity_domain.UserId(counselor_id),
                        ProfileModel.first_name: "Counselor",
                        ProfileModel.last_name: "User",
                        ProfileModel.avatar: None,
                        ProfileModel.curriculum_id: None,
                        ProfileModel.invitation_code: "COUNSELORUSR",
                    }
                )
            )
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client

        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                invalid_create = await client.post(
                    "/v1/study/rooms",
                    json={
                        "name": "Missing image",
                        "visibility": "visible",
                        "join_policy": "open",
                    },
                    headers=owner_headers,
                )
                assert invalid_create.status_code == 422
                created = await client.post(
                    "/v1/study/rooms",
                    json={
                        "name": "Original unethical name",
                        "image": "original-image",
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
                public_data = public_detail.json()["data"]
                assert public_data["name"] == "Original unethical name"
                assert public_data["image"] == "original-image"
                assert "role" not in public_data
                assert "has_pending_join_request" not in public_data
                assert public_data["invitation_code"] is None
                assert "pending_join_request_count" not in public_data
                assert set(public_data) == {
                    "room_id",
                    "image",
                    "name",
                    "description",
                    "join_policy",
                    "capacity",
                    "member_count",
                    "invitation_code",
                }

                edited = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={
                        "name": "Ethical room",
                        "image": "edited-image",
                        "description": None,
                    },
                    headers=owner_headers,
                )
                assert edited.status_code == 200, edited.text
                assert edited.json()["data"]["name"] == "Ethical room"
                assert edited.json()["data"]["image"] == "edited-image"
                assert edited.json()["data"]["description"] is None

                invalid_image_edit = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={"image": None},
                    headers=owner_headers,
                )
                assert invalid_image_edit.status_code == 422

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

                counselor_room = await client.post(
                    "/v1/study/rooms",
                    json={
                        "name": "Counselor Room",
                        "image": "counselor-room-image",
                        "visibility": "visible",
                        "join_policy": "open",
                    },
                    headers=counselor_headers,
                )
                assert counselor_room.status_code == 201
                counselor_room_id = counselor_room.json()["data"]["room_id"]
                archive_counselor = await client.post(
                    f"/v1/study/rooms/{counselor_room_id}/archive",
                    headers=counselor_headers,
                )
                assert archive_counselor.status_code == 200

                admin_room = await client.post(
                    "/v1/study/rooms",
                    json={
                        "name": "Admin Room",
                        "image": "admin-room-image",
                        "visibility": "visible",
                        "join_policy": "open",
                    },
                    headers=admin_headers,
                )
                assert admin_room.status_code == 201
                admin_room_id = admin_room.json()["data"]["room_id"]
                archive_admin = await client.post(
                    f"/v1/study/rooms/{admin_room_id}/archive",
                    headers=admin_headers,
                )
                assert archive_admin.status_code == 200

                counselor_join = await client.post(
                    f"/v1/study/rooms/{room_id}/join",
                    headers=counselor_headers,
                )
                assert counselor_join.status_code == 403

                admin_join = await client.post(
                    f"/v1/study/rooms/{room_id}/join",
                    headers=admin_headers,
                )
                assert admin_join.status_code == 403

                joined = await client.post(
                    f"/v1/study/rooms/{room_id}/join",
                    headers=member_headers,
                )
                assert joined.status_code == 201
                assert joined.json()["data"]["status"] == "joined"

                member_detail = await client.get(
                    f"/v1/study/rooms/{room_id}", headers=member_headers
                )
                assert member_detail.status_code == 200
                member_data = member_detail.json()["data"]
                assert member_data["role"] == "member"
                assert member_data["invitation_code"] is not None
                assert member_data["member_count"] == 2
                assert "pending_join_request_count" not in member_data

                owner_detail = await client.get(
                    f"/v1/study/rooms/{room_id}", headers=owner_headers
                )
                assert owner_detail.status_code == 200
                owner_data = owner_detail.json()["data"]
                assert owner_data["role"] == "owner"
                assert owner_data["invitation_code"] is not None
                assert "pending_join_request_count" not in owner_data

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

                missing_mode = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={},
                    headers=owner_headers,
                )
                assert missing_mode.status_code == 422
                invalid_timer = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "timer",
                        "planned_duration_minutes": (ENVS.STUDY.MAX_TIMER_MINUTES + 1),
                    },
                    headers=owner_headers,
                )
                assert invalid_timer.status_code == 422

                missing_source = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={"mode": "open_ended"},
                    headers=owner_headers,
                )
                assert missing_source.status_code == 422

                conflicting_source = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(uuid7()),
                        "plan_block_id": str(uuid7()),
                    },
                    headers=owner_headers,
                )
                assert conflicting_source.status_code == 422

                invalid_catalog = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(uuid7()),
                    },
                    headers=owner_headers,
                )
                assert invalid_catalog.status_code == 404

                selected_catalog_id = DIRECTORY_MANIFESTS.catalog[3].item_id

                counselor_start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(selected_catalog_id),
                    },
                    headers=counselor_headers,
                )
                assert counselor_start.status_code == 403

                admin_start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(selected_catalog_id),
                    },
                    headers=admin_headers,
                )
                assert admin_start.status_code == 403

                start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(selected_catalog_id),
                    },
                    headers=owner_headers,
                )
                assert start.status_code == 201, start.text
                started_data = start.json()["data"]
                session_id = started_data["session_id"]
                assert started_data["mode"] == "open_ended"
                assert started_data["planned_duration_minutes"] is None
                assert datetime.fromisoformat(started_data["stale_at"]) == (
                    datetime.fromisoformat(started_data["started_at"])
                    + timedelta(minutes=ENVS.STUDY.MAX_OPEN_SESSION_MINUTES)
                )
                active_summary = await client.get(
                    f"/v1/study/rooms/{room_id}/sessions/active"
                )
                assert active_summary.status_code == 200
                assert active_summary.json()["data"]["active_members"] == 1
                assert active_summary.json()["data"]["longest_sessions"][0][
                    "user_id"
                ] == str(owner_id)
                active_session = await client.get(
                    "/v1/study/sessions/active", headers=owner_headers
                )
                assert active_session.status_code == 200
                assert active_session.json()["data"]["mode"] == "open_ended"
                assert (
                    active_session.json()["data"]["stale_at"]
                    == started_data["stale_at"]
                )
                assert active_session.json()["data"]["catalog_id"] == str(
                    selected_catalog_id
                )
                counselor_active = await client.get(
                    "/v1/study/sessions/active",
                    headers=counselor_headers,
                )
                assert counselor_active.status_code == 403

                admin_active = await client.get(
                    "/v1/study/sessions/active",
                    headers=admin_headers,
                )
                assert admin_active.status_code == 403

                other_active = await client.get(
                    f"/v1/study/sessions/active?user_id={outsider_id}",
                    headers=owner_headers,
                )
                assert other_active.status_code == 403

                counselor_complete = await client.post(
                    f"/v1/study/sessions/{session_id}/complete",
                    headers=counselor_headers,
                )
                assert counselor_complete.status_code == 403

                admin_complete = await client.post(
                    f"/v1/study/sessions/{session_id}/complete",
                    headers=admin_headers,
                )
                assert admin_complete.status_code == 403

                second_start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(selected_catalog_id),
                    },
                    headers=owner_headers,
                )
                assert second_start.status_code == 409
                completed = await client.post(
                    f"/v1/study/sessions/{session_id}/complete",
                    headers=owner_headers,
                )
                assert completed.status_code == 200
                assert completed.json()["data"]["session_id"] == session_id
                empty_summary = await client.get(
                    f"/v1/study/rooms/{room_id}/sessions/active"
                )
                assert empty_summary.status_code == 200
                assert empty_summary.json()["data"] == {
                    "active_members": 0,
                    "longest_sessions": [],
                }
                repeated_completion = await client.post(
                    f"/v1/study/sessions/{session_id}/complete",
                    headers=owner_headers,
                )
                assert repeated_completion.status_code == 200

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

                expiring = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(selected_catalog_id),
                    },
                    headers=owner_headers,
                )
                assert expiring.status_code == 201
                expiring_id = expiring.json()["data"]["session_id"]
                async with session_maker.begin() as session:
                    await session.execute(
                        text(
                            "UPDATE study_sessions_v2 SET started_at = "
                            "current_timestamp - (:minutes * INTERVAL '1 minute') "
                            "WHERE id = :id"
                        ),
                        {
                            "minutes": ENVS.STUDY.MAX_OPEN_SESSION_MINUTES + 1,
                            "id": UUID(expiring_id),
                        },
                    )
                overdue_summary = await client.get(
                    f"/v1/study/rooms/{room_id}/sessions/active"
                )
                assert overdue_summary.status_code == 200
                assert overdue_summary.json()["data"]["active_members"] == 0
                timer = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "timer",
                        "planned_duration_minutes": 25,
                        "catalog_id": str(selected_catalog_id),
                    },
                    headers=owner_headers,
                )
                assert timer.status_code == 201, timer.text
                timer_id = timer.json()["data"]["session_id"]
                assert timer.json()["data"]["mode"] == "timer"
                async with session_maker() as session:
                    expired_row = (
                        (
                            await session.execute(
                                text(
                                    "SELECT status, staled_at FROM study_sessions_v2 "
                                    "WHERE id = :id"
                                ),
                                {"id": UUID(expiring_id)},
                            )
                        )
                        .tuples()
                        .one()
                    )
                    assert expired_row[0] == "STALE"
                    assert expired_row[1] is not None

                async with session_maker.begin() as session:
                    await session.execute(
                        text(
                            "UPDATE study_sessions_v2 SET started_at = "
                            "current_timestamp - INTERVAL '40 minutes' WHERE id = :id"
                        ),
                        {"id": UUID(timer_id)},
                    )
                timer_completion = await client.post(
                    f"/v1/study/sessions/{timer_id}/complete",
                    headers=owner_headers,
                )
                assert timer_completion.status_code == 200
                async with session_maker() as session:
                    timer_times = (
                        (
                            await session.execute(
                                text(
                                    "SELECT started_at, completed_at FROM study_sessions_v2 "
                                    "WHERE id = :id"
                                ),
                                {"id": UUID(timer_id)},
                            )
                        )
                        .tuples()
                        .one()
                    )
                    assert timer_times[1] - timer_times[0] == timedelta(minutes=25)
                recovery_session = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(selected_catalog_id),
                    },
                    headers=owner_headers,
                )
                assert recovery_session.status_code == 201, recovery_session.text
                recovery_session_id = recovery_session.json()["data"]["session_id"]
                async with session_maker.begin() as session:
                    await session.execute(
                        text(
                            "UPDATE study_sessions_v2 SET started_at = "
                            "current_timestamp - (:minutes * INTERVAL '1 minute') "
                            "WHERE id = :id"
                        ),
                        {
                            "minutes": ENVS.STUDY.MAX_OPEN_SESSION_MINUTES + 1,
                            "id": UUID(recovery_session_id),
                        },
                    )
                expired_recovery = await client.get(
                    "/v1/study/sessions/active", headers=owner_headers
                )
                assert expired_recovery.status_code == 200
                assert expired_recovery.json()["data"] is None
                stale_completion = await client.post(
                    f"/v1/study/sessions/{recovery_session_id}/complete",
                    headers=owner_headers,
                )
                assert stale_completion.status_code == 409
                async with session_maker() as session:
                    assert (
                        await session.scalar(
                            text(
                                "SELECT count(*) FROM outbox_events "
                                "WHERE event_type LIKE '%StudySessionStal%'"
                            )
                        )
                        == 0
                    )
                stale_reflection = await client.post(
                    f"/v1/study/sessions/{expiring_id}/reflection",
                    json={
                        "lesson_key": "mathematics",
                        "subject_keys": ["integral"],
                    },
                    headers=owner_headers,
                )
                assert stale_reflection.status_code == 409

                invalid_subject = await client.post(
                    f"/v1/study/sessions/{session_id}/reflection",
                    json={
                        "lesson_key": "mathematics",
                        "subject_keys": ["genetics"],
                    },
                    headers=owner_headers,
                )
                assert invalid_subject.status_code == 400

                counselor_reflection = await client.post(
                    f"/v1/study/sessions/{session_id}/reflection",
                    json={
                        "lesson_key": "mathematics",
                        "subject_keys": ["integral"],
                    },
                    headers=counselor_headers,
                )
                assert counselor_reflection.status_code == 403

                admin_reflection = await client.post(
                    f"/v1/study/sessions/{session_id}/reflection",
                    json={
                        "lesson_key": "mathematics",
                        "subject_keys": ["integral"],
                    },
                    headers=admin_headers,
                )
                assert admin_reflection.status_code == 403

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
                counselor_answer = await client.post(
                    f"/v1/study/reflections/{reflection_id}/answer",
                    json={"answer_key": valid_answer},
                    headers=counselor_headers,
                )
                assert counselor_answer.status_code == 403
                admin_answer = await client.post(
                    f"/v1/study/reflections/{reflection_id}/answer",
                    json={"answer_key": valid_answer},
                    headers=admin_headers,
                )
                assert admin_answer.status_code == 403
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
                    f"/v1/study/rooms/{room_id}/sessions",
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(selected_catalog_id),
                    },
                    headers=owner_headers,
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
                archived_summary = await client.get(
                    f"/v1/study/rooms/{room_id}/sessions/active"
                )
                assert archived_summary.status_code == 404
                immutable = await client.patch(
                    f"/v1/study/rooms/{room_id}",
                    json={"name": "Too late"},
                    headers=owner_headers,
                )
                assert immutable.status_code == 409

                # Study statistics endpoints tests
                # 1. Own statistics as student (weekly & monthly)
                own_weekly = await client.get(
                    "/v1/study/statistics?period=weekly",
                    headers=owner_headers,
                )
                assert own_weekly.status_code == 200, own_weekly.text
                weekly_data = own_weekly.json()["data"]
                assert weekly_data["period"] == "weekly"
                assert len(weekly_data["items"]) == 7
                assert isinstance(weekly_data["total_minutes"], int)
                assert weekly_data["total_minutes"] >= 0

                own_monthly = await client.get(
                    "/v1/study/statistics?period=monthly",
                    headers=owner_headers,
                )
                assert own_monthly.status_code == 200, own_monthly.text
                monthly_data = own_monthly.json()["data"]
                assert monthly_data["period"] == "monthly"
                assert len(monthly_data["items"]) == 4
                assert isinstance(monthly_data["total_minutes"], int)
                assert monthly_data["total_minutes"] >= 0

                # 2. Own statistics access control
                counselor_stats = await client.get(
                    "/v1/study/statistics?period=weekly",
                    headers=counselor_headers,
                )
                assert counselor_stats.status_code == 403

                admin_stats = await client.get(
                    "/v1/study/statistics?period=weekly",
                    headers=admin_headers,
                )
                assert admin_stats.status_code == 403

                unauth_stats = await client.get(
                    "/v1/study/statistics?period=weekly",
                )
                assert unauth_stats.status_code == 401

                invalid_period = await client.get(
                    "/v1/study/statistics?period=yearly",
                    headers=owner_headers,
                )
                assert invalid_period.status_code == 422

                # 3. Student statistics by student_id
                target_weekly = await client.get(
                    f"/v1/study/students/{owner_id}/statistics?period=weekly",
                    headers=counselor_headers,
                )
                assert target_weekly.status_code == 200, target_weekly.text
                target_weekly_data = target_weekly.json()["data"]
                assert target_weekly_data["period"] == "weekly"
                assert len(target_weekly_data["items"]) == 7

                target_monthly = await client.get(
                    f"/v1/study/students/{owner_id}/statistics?period=monthly",
                    headers=admin_headers,
                )
                assert target_monthly.status_code == 200, target_monthly.text
                target_monthly_data = target_monthly.json()["data"]
                assert target_monthly_data["period"] == "monthly"
                assert len(target_monthly_data["items"]) == 4

                # Query non-student (counselor) returns 404
                counselor_as_target = await client.get(
                    f"/v1/study/students/{counselor_id}/statistics?period=weekly",
                    headers=owner_headers,
                )
                assert counselor_as_target.status_code == 404

                # Query nonexistent student returns 404
                missing_student = await client.get(
                    f"/v1/study/students/{uuid7()}/statistics?period=weekly",
                    headers=owner_headers,
                )
                assert missing_student.status_code == 404

                # Unauthenticated student statistics returns 401
                unauth_student_stats = await client.get(
                    f"/v1/study/students/{owner_id}/statistics?period=weekly",
                )
                assert unauth_student_stats.status_code == 401

            async with session_maker() as session:
                history = (
                    await session.execute(
                        text(
                            "SELECT revision, name, image, description, capacity "
                            "FROM study_room_configuration_history "
                            "WHERE room_id = :room_id ORDER BY revision"
                        ),
                        {"room_id": UUID(room_id)},
                    )
                ).all()
                assert [row.revision for row in history] == [1, 2, 3, 4, 5]
                assert history[0].name == "Original unethical name"
                assert history[0].image == "original-image"
                assert history[1].name == "Ethical room"
                assert history[1].image == "edited-image"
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


@pytest.mark.e2e
def test_study_room_search_sort_projections_and_cursors(
    study_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(study_containers)

    async def scenario() -> None:
        viewer_id = uuid7()
        beta_owner_id = uuid7()
        collision_owner_id = uuid7()
        beta_member_one_id = uuid7()
        beta_member_two_id = uuid7()
        beta_pending_id = uuid7()
        removed_member_id = uuid7()
        admin_id = uuid7()
        alpha_id = uuid7()
        beta_id = uuid7()
        hidden_id = uuid7()
        archived_id = uuid7()
        deleted_id = uuid7()
        collision_id = uuid7()
        now = datetime.now(UTC)
        room_rows: list[dict[str, object]] = [
            {
                "id": alpha_id,
                "owner_id": viewer_id,
                "name": "Alpha Focus",
                "image": "alpha-image",
                "description": None,
                "visibility": "VISIBLE",
                "join_policy": "OPEN",
                "capacity": 5,
                "invitation_code": "AlphaCode",
                "status": "ACTIVE",
                "created_at": now - timedelta(hours=7),
                "archived_at": None,
                "deleted_at": None,
                "deleted_by": None,
                "configuration_version": 1,
                "member_count": 1,
            },
            {
                "id": beta_id,
                "owner_id": beta_owner_id,
                "name": "Beta Focus",
                "image": "beta-image",
                "description": None,
                "visibility": "VISIBLE",
                "join_policy": "APPROVAL_REQUIRED",
                "capacity": 10,
                "invitation_code": "BetaCode",
                "status": "ACTIVE",
                "created_at": now - timedelta(hours=6),
                "archived_at": None,
                "deleted_at": None,
                "deleted_by": None,
                "configuration_version": 1,
                "member_count": 4,
            },
            {
                "id": hidden_id,
                "owner_id": viewer_id,
                "name": "Hidden Focus",
                "image": "hidden-image",
                "description": None,
                "visibility": "HIDDEN",
                "join_policy": "OPEN",
                "capacity": None,
                "invitation_code": "SecretCode",
                "status": "ACTIVE",
                "created_at": now - timedelta(hours=5),
                "archived_at": None,
                "deleted_at": None,
                "deleted_by": None,
                "configuration_version": 1,
                "member_count": 1,
            },
            {
                "id": archived_id,
                "owner_id": viewer_id,
                "name": "Archived Focus",
                "image": "archived-image",
                "description": None,
                "visibility": "HIDDEN",
                "join_policy": "OPEN",
                "capacity": None,
                "invitation_code": "ArchivedCode",
                "status": "ARCHIVED",
                "created_at": now - timedelta(hours=4),
                "archived_at": now - timedelta(hours=1),
                "deleted_at": None,
                "deleted_by": None,
                "configuration_version": 1,
                "member_count": 1,
            },
            {
                "id": deleted_id,
                "owner_id": viewer_id,
                "name": "Deleted Focus",
                "image": "deleted-image",
                "description": None,
                "visibility": "VISIBLE",
                "join_policy": "OPEN",
                "capacity": None,
                "invitation_code": "DeletedCode",
                "status": "SOFT_DELETED",
                "created_at": now - timedelta(hours=3),
                "archived_at": None,
                "deleted_at": now - timedelta(minutes=30),
                "deleted_by": admin_id,
                "configuration_version": 1,
                "member_count": 1,
            },
            {
                "id": collision_id,
                "owner_id": collision_owner_id,
                "name": "SecretCode",
                "image": "collision-image",
                "description": None,
                "visibility": "VISIBLE",
                "join_policy": "OPEN",
                "capacity": None,
                "invitation_code": "CollisionCode",
                "status": "ACTIVE",
                "created_at": now - timedelta(hours=8),
                "archived_at": None,
                "deleted_at": None,
                "deleted_by": None,
                "configuration_version": 1,
                "member_count": 1,
            },
        ]
        membership_rows: list[dict[str, object]] = [
            {
                "room_id": room_id,
                "user_id": viewer_id,
                "joined_at": now - timedelta(hours=10),
                "role": "OWNER",
                "status": "ACTIVE",
                "left_at": None,
            }
            for room_id in (
                alpha_id,
                hidden_id,
                archived_id,
                deleted_id,
            )
        ]
        membership_rows.extend(
            [
                {
                    "room_id": beta_id,
                    "user_id": beta_owner_id,
                    "joined_at": now - timedelta(hours=10),
                    "role": "OWNER",
                    "status": "ACTIVE",
                    "left_at": None,
                },
                {
                    "room_id": beta_id,
                    "user_id": beta_member_one_id,
                    "joined_at": now - timedelta(hours=5),
                    "role": "MEMBER",
                    "status": "ACTIVE",
                    "left_at": None,
                },
                {
                    "room_id": beta_id,
                    "user_id": beta_member_two_id,
                    "joined_at": now - timedelta(hours=4),
                    "role": "MEMBER",
                    "status": "ACTIVE",
                    "left_at": None,
                },
                {
                    "room_id": beta_id,
                    "user_id": admin_id,
                    "joined_at": now - timedelta(hours=3),
                    "role": "ADMIN",
                    "status": "ACTIVE",
                    "left_at": None,
                },
                {
                    "room_id": alpha_id,
                    "user_id": removed_member_id,
                    "joined_at": now - timedelta(hours=5),
                    "role": "MEMBER",
                    "status": "LEFT",
                    "left_at": now - timedelta(minutes=5),
                },
                {
                    "room_id": collision_id,
                    "user_id": collision_owner_id,
                    "joined_at": now - timedelta(hours=10),
                    "role": "OWNER",
                    "status": "ACTIVE",
                    "left_at": None,
                },
            ]
        )
        seed_catalog_id = DIRECTORY_MANIFESTS.catalog[3].item_id
        session_rows: list[dict[str, object]] = [
            {
                "id": uuid7(),
                "room_id": alpha_id,
                "user_id": viewer_id,
                "catalog_id": seed_catalog_id,
                "plan_block_id": None,
                "started_at": now - timedelta(minutes=20),
                "status": "ACTIVE",
                "completed_at": None,
            },
            {
                "id": uuid7(),
                "room_id": alpha_id,
                "user_id": removed_member_id,
                "catalog_id": seed_catalog_id,
                "plan_block_id": None,
                "started_at": now - timedelta(minutes=15),
                "status": "ACTIVE",
                "completed_at": None,
            },
            {
                "id": uuid7(),
                "room_id": beta_id,
                "user_id": beta_member_one_id,
                "catalog_id": seed_catalog_id,
                "plan_block_id": None,
                "started_at": now - timedelta(minutes=10),
                "status": "ACTIVE",
                "completed_at": None,
            },
            {
                "id": uuid7(),
                "room_id": beta_id,
                "user_id": beta_member_two_id,
                "catalog_id": seed_catalog_id,
                "plan_block_id": None,
                "started_at": now - timedelta(minutes=5),
                "status": "ACTIVE",
                "completed_at": None,
            },
        ]
        request_rows: list[dict[str, object]] = [
            {
                "id": uuid7(),
                "room_id": beta_id,
                "user_id": beta_pending_id,
                "requested_at": now - timedelta(minutes=2),
                "status": "PENDING",
                "decided_at": None,
                "decided_by": None,
            }
        ]
        async with session_maker.begin() as session:
            await session.execute(
                text(
                    "INSERT INTO study_rooms (id, owner_id, name, image, description, "
                    "visibility, join_policy, capacity, invitation_code, status, "
                    "created_at, archived_at, deleted_at, deleted_by, "
                    "configuration_version, member_count) VALUES (:id, :owner_id, :name, "
                    ":image, :description, :visibility, :join_policy, :capacity, "
                    ":invitation_code, :status, :created_at, "
                    ":archived_at, :deleted_at, :deleted_by, :configuration_version, :member_count)"
                ),
                room_rows,
            )
            await session.execute(
                text(
                    "INSERT INTO study_room_memberships (room_id, user_id, joined_at, "
                    "role, status, left_at) VALUES (:room_id, :user_id, :joined_at, "
                    ":role, :status, :left_at)"
                ),
                membership_rows,
            )
            await session.execute(
                text(
                    "INSERT INTO study_sessions_v2 (id, room_id, user_id, catalog_id, "
                    "plan_block_id, started_at, mode, status, completed_at) VALUES "
                    "(:id, :room_id, :user_id, :catalog_id, :plan_block_id, "
                    ":started_at, 'OPEN_ENDED', :status, :completed_at)"
                ),
                session_rows,
            )
            await session.execute(
                text(
                    "INSERT INTO study_room_join_requests "
                    "(id, room_id, user_id, requested_at, status, decided_at, decided_by) "
                    "VALUES (:id, :room_id, :user_id, :requested_at, :status, "
                    ":decided_at, :decided_by)"
                ),
                request_rows,
            )
            await session.execute(text("SET LOCAL enable_seqscan = off"))
            await session.execute(text("SET LOCAL enable_sort = off"))
            membership_plan = "\n".join(
                (
                    await session.scalars(
                        text(
                            "EXPLAIN (ANALYZE, BUFFERS) SELECT user_id, room_id "
                            "FROM study_room_memberships WHERE status = 'ACTIVE' "
                            "ORDER BY user_id, room_id"
                        )
                    )
                ).all()
            )
            active_session_plan = "\n".join(
                (
                    await session.scalars(
                        text(
                            "EXPLAIN (ANALYZE, BUFFERS) SELECT room_id, user_id "
                            "FROM study_sessions_v2 WHERE status = 'ACTIVE' "
                            "ORDER BY room_id, user_id"
                        )
                    )
                ).all()
            )
            assert "ix_study_active_membership_user_room" in membership_plan
            assert "ix_study_active_session_room_user" in active_session_plan

        viewer_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(viewer_id, identity_domain.PlatformRole.USER)}"
        }
        beta_owner_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(beta_owner_id, identity_domain.PlatformRole.USER)}"
        }
        beta_member_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(beta_member_one_id, identity_domain.PlatformRole.USER)}"
        }
        beta_pending_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(beta_pending_id, identity_domain.PlatformRole.USER)}"
        }
        beta_admin_headers: dict[str, str] = {
            "Authorization": f"Bearer {_token(admin_id, identity_domain.PlatformRole.USER)}"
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
                newest = await client.get("/v1/study/rooms")
                assert newest.status_code == 200
                assert newest.json()["data"]["total_count"] == 3
                newest_items = newest.json()["data"]["items"]
                assert [item["room_id"] for item in newest_items] == [
                    str(beta_id),
                    str(alpha_id),
                    str(collision_id),
                ]
                assert newest_items[0]["image"] == "beta-image"
                assert set(newest_items[0]) == {
                    "room_id",
                    "name",
                    "image",
                    "join_policy",
                }
                assert all("caller_status" not in item for item in newest_items)

                authenticated_newest = await client.get(
                    "/v1/study/rooms", headers=beta_pending_headers
                )
                assert authenticated_newest.status_code == 200
                authenticated_items = {
                    item["room_id"]: item["caller_status"]
                    for item in authenticated_newest.json()["data"]["items"]
                }
                assert authenticated_items[str(beta_id)] == "pending"
                assert authenticated_items[str(alpha_id)] == "not_member"
                assert authenticated_items[str(collision_id)] == "not_member"
                for member_headers in (
                    beta_owner_headers,
                    beta_admin_headers,
                    beta_member_headers,
                ):
                    member_discovery = await client.get(
                        "/v1/study/rooms",
                        params={"text": "BetaCode"},
                        headers=member_headers,
                    )
                    assert (
                        member_discovery.json()["data"]["items"][0]["caller_status"]
                        == "member"
                    )

                viewer_discovery = await client.get(
                    "/v1/study/rooms", headers=viewer_headers
                )
                viewer_items = {
                    item["room_id"]: item["caller_status"]
                    for item in viewer_discovery.json()["data"]["items"]
                }
                assert viewer_items[str(alpha_id)] == "member"
                assert viewer_items[str(beta_id)] == "not_member"

                exact_pending = await client.get(
                    "/v1/study/rooms",
                    params={"text": "BetaCode"},
                    headers=beta_pending_headers,
                )
                assert exact_pending.json()["data"]["items"][0]["caller_status"] == (
                    "pending"
                )

                beta_owner_detail = await client.get(
                    f"/v1/study/rooms/{beta_id}", headers=beta_owner_headers
                )
                assert beta_owner_detail.status_code == 200
                beta_owner_data = beta_owner_detail.json()["data"]
                assert beta_owner_data["role"] == "owner"
                assert beta_owner_data["invitation_code"] == "BetaCode"
                assert beta_owner_data["member_count"] == 4
                assert beta_owner_data["pending_join_request_count"] == 1

                beta_admin_detail = await client.get(
                    f"/v1/study/rooms/{beta_id}", headers=beta_admin_headers
                )
                assert beta_admin_detail.status_code == 200
                beta_admin_data = beta_admin_detail.json()["data"]
                assert beta_admin_data["role"] == "admin"
                assert beta_admin_data["invitation_code"] == "BetaCode"
                assert beta_admin_data["pending_join_request_count"] == 1

                beta_member_detail = await client.get(
                    f"/v1/study/rooms/{beta_id}", headers=beta_member_headers
                )
                assert beta_member_detail.status_code == 200
                beta_member_data = beta_member_detail.json()["data"]
                assert beta_member_data["role"] == "member"
                assert beta_member_data["invitation_code"] == "BetaCode"
                assert beta_member_data["has_pending_join_request"] is False
                assert "pending_join_request_count" not in beta_member_data

                beta_pending_detail = await client.get(
                    f"/v1/study/rooms/{beta_id}", headers=beta_pending_headers
                )
                assert beta_pending_detail.status_code == 200
                beta_pending_data = beta_pending_detail.json()["data"]
                assert beta_pending_data["role"] is None
                assert beta_pending_data["has_pending_join_request"] is True

                alpha_member_detail = await client.get(
                    f"/v1/study/rooms/{alpha_id}", headers=viewer_headers
                )
                assert alpha_member_detail.status_code == 200
                assert (
                    "has_pending_join_request" not in alpha_member_detail.json()["data"]
                )

                members = await client.get(
                    "/v1/study/rooms",
                    params={"sort": "members"},
                    headers=viewer_headers,
                )
                assert members.status_code == 200
                assert members.json()["data"]["total_count"] == 3
                member_items = members.json()["data"]["items"]
                assert member_items[0]["room_id"] == str(beta_id)
                assert member_items[0]["image"] == "beta-image"
                assert member_items[0]["member_count"] == 4
                assert set(member_items[0]) == {
                    "room_id",
                    "name",
                    "image",
                    "join_policy",
                    "caller_status",
                    "capacity",
                    "member_count",
                }

                online = await client.get(
                    "/v1/study/rooms",
                    params={"sort": "online_members"},
                    headers=viewer_headers,
                )
                assert online.status_code == 200
                assert online.json()["data"]["total_count"] == 3
                online_items = online.json()["data"]["items"]
                assert online_items[0]["room_id"] == str(beta_id)
                assert online_items[0]["image"] == "beta-image"
                assert online_items[0]["online_member_count"] == 2
                alpha_online = next(
                    item for item in online_items if item["room_id"] == str(alpha_id)
                )
                assert alpha_online["online_member_count"] == 1
                assert set(alpha_online) == {
                    "room_id",
                    "name",
                    "image",
                    "join_policy",
                    "caller_status",
                    "online_member_count",
                }

                name_search = await client.get(
                    "/v1/study/rooms", params={"text": "  alpha  "}
                )
                assert name_search.json()["data"]["total_count"] == 1
                assert [
                    item["room_id"] for item in name_search.json()["data"]["items"]
                ] == [str(alpha_id)]
                code_search = await client.get(
                    "/v1/study/rooms", params={"text": "SecretCode"}
                )
                assert code_search.json()["data"]["total_count"] == 1
                assert [
                    item["room_id"] for item in code_search.json()["data"]["items"]
                ] == [str(hidden_id)]
                mismatched_policy = await client.get(
                    "/v1/study/rooms",
                    params={
                        "text": "SecretCode",
                        "join_policy": "approval_required",
                    },
                )
                assert mismatched_policy.json()["data"]["total_count"] == 0
                assert mismatched_policy.json()["data"]["items"] == []

                for sort in ("newest", "members", "online_members"):
                    first_page = await client.get(
                        "/v1/study/rooms", params={"sort": sort, "limit": 1}
                    )
                    cursor = first_page.json()["data"]["next_cursor"]
                    assert cursor is not None
                    second_page = await client.get(
                        "/v1/study/rooms",
                        params={"sort": sort, "limit": 1, "cursor": cursor},
                    )
                    assert second_page.status_code == 200
                    assert len(second_page.json()["data"]["items"]) == 1
                mismatched_cursor = await client.get(
                    "/v1/study/rooms",
                    params={"sort": "members", "cursor": cursor},
                )
                assert mismatched_cursor.status_code == 400
                malformed_cursor = await client.get(
                    "/v1/study/rooms", params={"cursor": "not-a-cursor"}
                )
                assert malformed_cursor.status_code == 400
                invalid_optional_token = await client.get(
                    "/v1/study/rooms",
                    headers={"Authorization": "Bearer invalid-token"},
                )
                assert invalid_optional_token.status_code == 401

                mine = await client.get("/v1/study/rooms/mine", headers=viewer_headers)
                assert mine.json()["data"]["total_count"] == 3
                mine_ids = {item["room_id"] for item in mine.json()["data"]["items"]}
                assert mine_ids == {
                    str(alpha_id),
                    str(hidden_id),
                    str(archived_id),
                }
                assert all(
                    "caller_status" not in item for item in mine.json()["data"]["items"]
                )
                mine_visibility = {
                    item["room_id"]: item["visibility"]
                    for item in mine.json()["data"]["items"]
                }
                assert mine_visibility == {
                    str(alpha_id): "visible",
                    str(hidden_id): "hidden",
                    str(archived_id): "hidden",
                }
                mine_name_search = await client.get(
                    "/v1/study/rooms/mine",
                    params={"text": "archived"},
                    headers=viewer_headers,
                )
                assert [
                    item["room_id"] for item in mine_name_search.json()["data"]["items"]
                ] == [str(archived_id)]
                assert mine_name_search.json()["data"]["total_count"] == 1

                room_names = await client.post(
                    "/v1/study/rooms/names/query",
                    json={
                        "room_ids": [
                            str(archived_id),
                            str(hidden_id),
                            str(alpha_id),
                        ]
                    },
                    headers=viewer_headers,
                )
                assert room_names.status_code == 200
                assert room_names.json()["data"] == {
                    "items": [
                        {"room_id": str(archived_id), "name": "Archived Focus"},
                        {"room_id": str(hidden_id), "name": "Hidden Focus"},
                        {"room_id": str(alpha_id), "name": "Alpha Focus"},
                    ]
                }
                assert (
                    await client.post(
                        "/v1/study/rooms/names/query",
                        json={"room_ids": [str(deleted_id)]},
                        headers=viewer_headers,
                    )
                ).status_code == 404
                assert (
                    await client.post(
                        "/v1/study/rooms/names/query",
                        json={"room_ids": [str(uuid7())]},
                        headers=viewer_headers,
                    )
                ).status_code == 404
                assert (
                    await client.post(
                        "/v1/study/rooms/names/query",
                        json={"room_ids": [str(alpha_id), str(alpha_id)]},
                        headers=viewer_headers,
                    )
                ).status_code == 422
                assert (
                    await client.post(
                        "/v1/study/rooms/names/query",
                        json={"room_ids": []},
                        headers=viewer_headers,
                    )
                ).status_code == 422
                assert (
                    await client.post(
                        "/v1/study/rooms/names/query",
                        json={"room_ids": [str(uuid7()) for _ in range(101)]},
                        headers=viewer_headers,
                    )
                ).status_code == 422
                assert (
                    await client.post(
                        "/v1/study/rooms/names/query",
                        json={"room_ids": ["not-a-uuid"]},
                        headers=viewer_headers,
                    )
                ).status_code == 422
                assert (
                    await client.post(
                        "/v1/study/rooms/names/query",
                        json={"room_ids": [str(alpha_id)]},
                    )
                ).status_code == 401

                for sort in ("newest", "members", "online_members"):
                    mine_sorted = await client.get(
                        "/v1/study/rooms/mine",
                        params={"sort": sort, "limit": 1},
                        headers=viewer_headers,
                    )
                    assert mine_sorted.status_code == 200
                    assert mine_sorted.json()["data"]["total_count"] == 3
                    assert "visibility" in mine_sorted.json()["data"]["items"][0]
                mine_code_search = await client.get(
                    "/v1/study/rooms/mine",
                    params={"text": "SecretCode"},
                    headers=viewer_headers,
                )
                assert mine_code_search.json()["data"]["items"] == []

                hidden_summary = await client.get(
                    f"/v1/study/rooms/{hidden_id}/sessions/active"
                )
                assert hidden_summary.status_code == 200
                assert hidden_summary.json()["data"] == {
                    "active_members": 0,
                    "longest_sessions": [],
                }
                archived_summary = await client.get(
                    f"/v1/study/rooms/{archived_id}/sessions/active"
                )
                assert archived_summary.status_code == 404
                missing_summary = await client.get(
                    f"/v1/study/rooms/{uuid7()}/sessions/active"
                )
                assert missing_summary.status_code == 404

                schema = (await client.get("/openapi.json")).json()
                schemas = schema["components"]["schemas"]
                assert (
                    "has_pending_join_request"
                    in schemas["RoomDetailViewOut"]["properties"]
                )
                assert "total_count" in schemas["RoomPageOut"]["properties"]
                assert "visibility" in schemas["MyNewestRoomSummaryOut"]["properties"]
                assert "/v1/study/sessions" not in schema["paths"]
                assert "/v1/study/rooms/{room_id}/admissions" not in schema["paths"]
                join_operation = schema["paths"]["/v1/study/rooms/{room_id}/join"][
                    "post"
                ]
                assert set(join_operation["responses"]) == {
                    "201",
                    "401",
                    "403",
                    "404",
                    "409",
                    "422",
                }
                assert "requestBody" not in join_operation
                summary_operation = schema["paths"][
                    "/v1/study/rooms/{room_id}/sessions/active"
                ]["get"]
                assert set(summary_operation["responses"]) == {"200", "404", "422"}
                start_operation = schema["paths"]["/v1/study/rooms/{room_id}/sessions"][
                    "post"
                ]
                assert set(start_operation["responses"]) == {
                    "201",
                    "401",
                    "403",
                    "404",
                    "409",
                    "422",
                }
                assert start_operation["requestBody"]["required"] is True
                assert set(schemas["SessionCreatedOut"]["properties"]) == {
                    "session_id",
                    "mode",
                    "planned_duration_minutes",
                    "started_at",
                    "stale_at",
                }
                assert "mode" in schemas["StartSessionIn"]["required"]
                recovery_operation = schema["paths"]["/v1/study/sessions/active"]["get"]
                assert set(recovery_operation["responses"]) == {
                    "200",
                    "401",
                    "403",
                    "422",
                }
                for path in ("/v1/study/rooms", "/v1/study/rooms/mine"):
                    operation = schema["paths"][path]["get"]
                    parameter_names = {
                        parameter["name"] for parameter in operation["parameters"]
                    }
                    assert {"text", "sort", "cursor", "limit"} <= parameter_names
                    expected_responses: set[str] = {"200", "400", "401", "422"}
                    assert set(operation["responses"]) == expected_responses
                names_operation = schema["paths"]["/v1/study/rooms/names/query"]["post"]
                assert set(names_operation["responses"]) == {
                    "200",
                    "401",
                    "404",
                    "422",
                }
                assert names_operation["requestBody"]["required"] is True
                assert set(schemas["RoomNamesQueryIn"]["properties"]) == {"room_ids"}
                assert set(schemas["RoomNamesQueryOut"]["properties"]) == {"items"}
                assert set(schemas["RoomNameOut"]["properties"]) == {
                    "room_id",
                    "name",
                }
                assert schema["components"]["schemas"]["RoomSort"]["enum"] == [
                    "newest",
                    "members",
                    "online_members",
                ]
                assert schema["components"]["schemas"]["RoomCallerStatus"]["enum"] == [
                    "member",
                    "not_member",
                    "pending",
                ]
                assert "/v1/study/statistics" in schema["paths"]
                assert {"200", "400", "401", "403", "422"} <= set(
                    schema["paths"]["/v1/study/statistics"]["get"]["responses"]
                )
                assert "/v1/study/students/{student_id}/statistics" in schema["paths"]
                assert {"200", "400", "401", "404", "422"} <= set(
                    schema["paths"]["/v1/study/students/{student_id}/statistics"][
                        "get"
                    ]["responses"]
                )
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
