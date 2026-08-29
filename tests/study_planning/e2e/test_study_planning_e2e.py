import asyncio
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.counselor_relations import domain as relations_domain
from src.modules.counselor_relations.infra.db_models import StudentRelationModel
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.learning_directory import domain as directory_domain
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import LearningDirectoryRepository
from src.modules.study.application import services as study_services
from src.modules.study_planning import domain as planning_domain
from src.modules.study_planning.application import services as planning_services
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
    ENVS.JWT.SECRET_KEY = "study-planning-e2e-secret-at-least-32-bytes"

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.downgrade(config, "91a3c4d5e6f7")
    command.upgrade(config, "head")
    command.check(config)
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _headers(user_id: UUID, role: identity_domain.PlatformRole) -> dict[str, str]:
    token = JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    ).create_access(TokenIdentity(user_id=identity_domain.UserId(user_id), role=role))
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.e2e
def test_daily_plans_and_planned_session_flow(
    study_planning_containers: ContainerEndpoints,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_maker = _configure(study_planning_containers)

    async def scenario() -> None:
        await LearningDirectoryBootstrapService(
            repo=LearningDirectoryRepository(),
            session_maker=session_maker,
            outbox_writer=OutboxWriter(PostgresEventRepo()),
        ).reconcile()
        student_id, counselor_id, other_counselor_id = uuid4(), uuid4(), uuid4()
        now = datetime.now(UTC)
        async with session_maker.begin() as session:
            await session.execute(
                sa.insert(StudentRelationModel).values(
                    {
                        StudentRelationModel.student_id: relations_domain.StudentId(
                            student_id
                        ),
                        StudentRelationModel.assigned_counselor_id: relations_domain.CounselorId(
                            counselor_id
                        ),
                        StudentRelationModel.assigned_at: now,
                        StudentRelationModel.created_at: now,
                        StudentRelationModel.updated_at: now,
                    }
                )
            )

        catalog_id = directory_domain.CATALOG_ITEM_MANIFEST[0].item_id
        target_date = datetime.now(planning_domain.TEHRAN).date() + timedelta(days=1)
        payload: dict[str, object] = {
            "plan_date": target_date.isoformat(),
            "wake_time": "07:00:00",
            "sleep_time": "08:00:00",
            "blocks": [
                {
                    "start_time": "07:00:00",
                    "end_time": "08:00:00",
                    "kind": "study",
                    "catalog_id": str(catalog_id),
                    "study_method": "study",
                    "study_material": "textbook",
                }
            ],
        }
        student_headers = _headers(student_id, identity_domain.PlatformRole.USER)
        counselor_headers = _headers(
            counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        other_headers = _headers(
            other_counselor_id, identity_domain.PlatformRole.COUNSELOR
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
                self_created = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=student_headers,
                    json=payload,
                )
                assert self_created.status_code == 201, self_created.text
                self_plan = self_created.json()["data"]
                original_block_id = self_plan["blocks"][0]["block_id"]
                assert self_plan["timezone"] == "Asia/Tehran"

                duplicate = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=student_headers,
                    json=payload,
                )
                assert duplicate.status_code == 409
                race_payload = {
                    **payload,
                    "plan_date": (target_date + timedelta(days=1)).isoformat(),
                }
                race_results = await asyncio.gather(
                    client.post(
                        "/v1/study-planning/plans/self",
                        headers=student_headers,
                        json=race_payload,
                    ),
                    client.post(
                        "/v1/study-planning/plans/self",
                        headers=student_headers,
                        json=race_payload,
                    ),
                )
                assert sorted(response.status_code for response in race_results) == [
                    201,
                    409,
                ]
                invalid_catalog_payload = {
                    "plan_date": target_date.isoformat(),
                    "wake_time": "07:00:00",
                    "sleep_time": "08:00:00",
                    "blocks": [
                        {
                            "start_time": "07:00:00",
                            "end_time": "08:00:00",
                            "kind": "study",
                            "catalog_id": str(uuid4()),
                            "study_method": "study",
                            "study_material": "textbook",
                        }
                    ],
                }
                assert (
                    await client.post(
                        f"/v1/study-planning/students/{student_id}/plans",
                        headers=other_headers,
                        json=invalid_catalog_payload,
                    )
                ).status_code == 403

                invalid_catalog = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json=invalid_catalog_payload,
                )
                assert invalid_catalog.status_code == 404

                invalid_gap_payload = {
                    "plan_date": target_date.isoformat(),
                    "wake_time": "07:00:00",
                    "sleep_time": "08:00:00",
                    "blocks": [
                        {
                            "start_time": "07:00:00",
                            "end_time": "07:20:00",
                            "kind": "activity",
                            "activity_type": "rest",
                        },
                        {
                            "start_time": "07:30:00",
                            "end_time": "08:00:00",
                            "kind": "study",
                            "catalog_id": str(catalog_id),
                            "study_method": "video",
                        },
                    ],
                }
                invalid_gap = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json=invalid_gap_payload,
                )
                assert invalid_gap.status_code == 400

                malformed_activity = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json={
                        **payload,
                        "blocks": [
                            {
                                "start_time": "07:00:00",
                                "end_time": "08:00:00",
                                "kind": "activity",
                                "activity_type": "rest",
                                "catalog_id": str(catalog_id),
                            }
                        ],
                    },
                )
                assert malformed_activity.status_code == 422

                counselor_created = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json=payload,
                )
                assert counselor_created.status_code == 201, counselor_created.text
                counselor_plan = counselor_created.json()["data"]
                counselor_plan_id = counselor_plan["plan_id"]
                counselor_block_id = counselor_plan["blocks"][0]["block_id"]
                listed = await client.get(
                    "/v1/study-planning/plans",
                    params={"date": target_date.isoformat()},
                    headers=student_headers,
                )
                assert listed.status_code == 200
                assert len(listed.json()["data"]["items"]) == 2

                forbidden_replace = await client.put(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=counselor_headers,
                    json={
                        "expected_revision": 1,
                        "wake_time": payload["wake_time"],
                        "sleep_time": payload["sleep_time"],
                        "blocks": payload["blocks"],
                    },
                )
                assert forbidden_replace.status_code == 403

                replacement_blocks = [
                    {
                        "start_time": "07:00:00",
                        "end_time": "07:15:00",
                        "kind": "activity",
                        "activity_type": "rest",
                    },
                    {
                        "start_time": "07:15:00",
                        "end_time": "08:00:00",
                        "kind": "study",
                        "catalog_id": str(catalog_id),
                        "study_method": "study",
                        "study_material": "textbook",
                    },
                ]
                replaced = await client.put(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=student_headers,
                    json={
                        "expected_revision": 1,
                        "wake_time": payload["wake_time"],
                        "sleep_time": payload["sleep_time"],
                        "blocks": replacement_blocks,
                    },
                )
                assert replaced.status_code == 200, replaced.text
                assert replaced.json()["data"]["revision"] == 2
                replaced_blocks = replaced.json()["data"]["blocks"]
                activity_block_id = replaced_blocks[0]["block_id"]
                block_id = replaced_blocks[1]["block_id"]
                assert "catalog_id" not in replaced_blocks[0]
                assert "activity_type" not in replaced_blocks[1]

                async with session_maker() as session:
                    base_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_blocks WHERE plan_id = :plan_id"
                        ),
                        {"plan_id": UUID(self_plan["plan_id"])},
                    )
                    activity_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_activity_blocks "
                            "WHERE block_id = :block_id"
                        ),
                        {"block_id": UUID(activity_block_id)},
                    )
                    study_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_study_blocks "
                            "WHERE block_id = :block_id"
                        ),
                        {"block_id": UUID(block_id)},
                    )
                    replaced_detail_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_study_blocks "
                            "WHERE block_id = :block_id"
                        ),
                        {"block_id": UUID(original_block_id)},
                    )
                assert base_count == 2
                assert activity_count == 1
                assert study_count == 1
                assert replaced_detail_count == 0

                stale = await client.put(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=student_headers,
                    json={
                        "expected_revision": 1,
                        "wake_time": payload["wake_time"],
                        "sleep_time": payload["sleep_time"],
                        "blocks": payload["blocks"],
                    },
                )
                assert stale.status_code == 409
                deleted = await client.delete(
                    f"/v1/study-planning/plans/{counselor_plan_id}",
                    headers=counselor_headers,
                )
                assert deleted.status_code == 200
                async with session_maker() as session:
                    deleted_base_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_blocks "
                            "WHERE id = :block_id"
                        ),
                        {"block_id": UUID(counselor_block_id)},
                    )
                    deleted_detail_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_study_blocks "
                            "WHERE block_id = :block_id"
                        ),
                        {"block_id": UUID(counselor_block_id)},
                    )
                assert deleted_base_count == 0
                assert deleted_detail_count == 0

                room = await client.post(
                    "/v1/study/rooms",
                    headers=student_headers,
                    json={
                        "name": "Planned study room",
                        "visibility": "hidden",
                        "join_policy": "open",
                        "capacity": None,
                    },
                )
                assert room.status_code == 201, room.text
                room_id = room.json()["data"]["room_id"]
                mine = await client.get("/v1/study/rooms/mine", headers=student_headers)
                assert mine.status_code == 200, mine.text
                assert mine.json()["data"]["items"][0]["room_id"] == room_id

                start_local = datetime.combine(
                    target_date, time(7, 30), planning_domain.TEHRAN
                )
                fixed_start = start_local.astimezone(UTC)
                monkeypatch.setattr(planning_services, "utc_now", lambda: fixed_start)
                frozen_edit = await client.put(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=student_headers,
                    json={
                        "expected_revision": 2,
                        "wake_time": payload["wake_time"],
                        "sleep_time": payload["sleep_time"],
                        "blocks": payload["blocks"],
                    },
                )
                assert frozen_edit.status_code == 409
                monkeypatch.setattr(
                    study_services,
                    "_now",
                    lambda: datetime.combine(
                        target_date, time(7, 5), planning_domain.TEHRAN
                    ).astimezone(UTC),
                )
                activity_start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={"plan_block_id": activity_block_id},
                )
                assert activity_start.status_code == 409

                monkeypatch.setattr(study_services, "_now", lambda: fixed_start)
                started = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={"plan_block_id": block_id},
                )
                assert started.status_code == 201, started.text
                first_session_id = started.json()["data"]["session_id"]
                active = await client.get(
                    "/v1/study/sessions/active", headers=student_headers
                )
                assert active.json()["data"]["plan_block_id"] == block_id
                assert active.json()["data"]["catalog_id"] == str(catalog_id)
                active_conflict = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={"plan_block_id": block_id},
                )
                assert active_conflict.status_code == 409
                assert (
                    await client.post(
                        f"/v1/study/sessions/{first_session_id}/complete",
                        headers=student_headers,
                    )
                ).status_code == 200
                repeated = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={"plan_block_id": block_id},
                )
                assert repeated.status_code == 201
                repeated_session_id = repeated.json()["data"]["session_id"]
                assert (
                    await client.post(
                        f"/v1/study/sessions/{repeated_session_id}/complete",
                        headers=student_headers,
                    )
                ).status_code == 200

                monkeypatch.setattr(
                    study_services,
                    "_now",
                    lambda: fixed_start + timedelta(hours=1),
                )
                outside_window = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={"plan_block_id": block_id},
                )
                assert outside_window.status_code == 409

                generic = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={"catalog_id": str(catalog_id)},
                )
                assert generic.status_code == 201

                async with session_maker() as session:
                    explained = await session.execute(
                        sa.text(
                            "EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM study_plans "
                            "WHERE student_id = :student_id AND plan_date = :plan_date"
                        ),
                        {"student_id": student_id, "plan_date": target_date},
                    )
                    assert explained.all()

                schema = app.openapi()
                block_input_schema = schema["components"]["schemas"]["PlanBlockIn"]
                block_output_schema = schema["components"]["schemas"]["PlanBlockOut"]
                assert len(block_input_schema["oneOf"]) == 2
                assert block_input_schema["discriminator"]["propertyName"] == "kind"
                assert len(block_output_schema["oneOf"]) == 2
                assert block_output_schema["discriminator"]["propertyName"] == "kind"
                assert set(
                    schema["paths"]["/v1/study-planning/plans/self"]["post"][
                        "responses"
                    ]
                ) == {"201", "400", "401", "403", "404", "409", "422"}
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
