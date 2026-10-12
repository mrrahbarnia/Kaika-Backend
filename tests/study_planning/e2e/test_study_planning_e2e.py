import asyncio
from datetime import UTC, datetime, time, timedelta
from typing import Any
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
from src.modules.events import OutboxWriter, event_type_for
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.learning_directory import domain as directory_domain
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import (
    LearningDirectoryRepository,
    get_bundled_directory_manifests,
)
from src.modules.study.application import services as study_services
from src.modules.study_planning import domain as planning_domain
from src.modules.study_planning.application import queries as planning_queries
from src.modules.study_planning.application import report_services
from src.modules.study_planning.application import services as planning_services
from src.modules.study_planning.infra.db_models import StudyPlanModel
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
    ENVS.JWT.SECRET_KEY = "study-planning-e2e-secret-at-least-32-bytes"

    config = Config("alembic.ini")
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
        directory_bootstrap = LearningDirectoryBootstrapService(
            repo=LearningDirectoryRepository(),
            session_maker=session_maker,
            outbox_writer=OutboxWriter(PostgresEventRepo()),
        )
        await directory_bootstrap.seed_required_data()
        await directory_bootstrap.reconcile(
            catalog_manifest=DIRECTORY_MANIFESTS.catalog,
            instructor_manifest=DIRECTORY_MANIFESTS.instructors,
            resource_manifest=DIRECTORY_MANIFESTS.resources,
            academic_manifest=DIRECTORY_MANIFESTS.academic,
        )
        student_id, other_student_id, counselor_id, other_counselor_id, admin_id = (
            uuid4(),
            uuid4(),
            uuid4(),
            uuid4(),
            uuid4(),
        )
        now = datetime.now(UTC)
        grade_eleven = next(
            grade
            for grade in DIRECTORY_MANIFESTS.academic.grades
            if grade.ordinal == 11
        )
        curriculum_id = next(
            item.curriculum_id
            for item in DIRECTORY_MANIFESTS.academic.curricula
            if item.grade_id == grade_eleven.grade_id
        )
        experimental_track_id = next(
            track.track_id
            for track in DIRECTORY_MANIFESTS.academic.tracks
            if track.code is directory_domain.AcademicTrackCode.EXPERIMENTAL_SCIENCES
        )
        unrelated_curriculum_id = next(
            item.curriculum_id
            for item in DIRECTORY_MANIFESTS.academic.curricula
            if item.grade_id == grade_eleven.grade_id
            and item.track_id == experimental_track_id
        )
        async with session_maker.begin() as session:
            for index, seeded_student_id in enumerate(
                (student_id, other_student_id), start=1
            ):
                await session.execute(
                    sa.insert(AccountModel).values(
                        {
                            AccountModel.id: identity_domain.UserId(seeded_student_id),
                            AccountModel.hashed_password: "seed-hash",
                            AccountModel.pending_password_hash: None,
                            AccountModel.phone_number: f"+9891000000{index:02d}",
                            AccountModel.role: identity_domain.PlatformRole.USER,
                            AccountModel.status: identity_domain.AccountStatus.ACTIVE,
                            AccountModel.created_at: now,
                            AccountModel.updated_at: now,
                            AccountModel.activated_at: now,
                        }
                    )
                )
                await session.execute(
                    sa.insert(ProfileModel).values(
                        {
                            ProfileModel.user_id: identity_domain.UserId(
                                seeded_student_id
                            ),
                            ProfileModel.first_name: "Student",
                            ProfileModel.last_name: str(index),
                            ProfileModel.avatar: "avatar",
                            ProfileModel.curriculum_id: identity_domain.CurriculumId(
                                curriculum_id
                            ),
                            ProfileModel.invitation_code: f"STUDENT{index:05d}",
                            ProfileModel.invited_by_user_id: None,
                        }
                    )
                )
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
            await session.execute(
                sa.insert(StudentRelationModel).values(
                    {
                        StudentRelationModel.student_id: relations_domain.StudentId(
                            other_student_id
                        ),
                        StudentRelationModel.assigned_counselor_id: relations_domain.CounselorId(
                            admin_id
                        ),
                        StudentRelationModel.assigned_at: now,
                        StudentRelationModel.created_at: now,
                        StudentRelationModel.updated_at: now,
                    }
                )
            )

        catalog_id = DIRECTORY_MANIFESTS.catalog[0].item_id
        resource_id = DIRECTORY_MANIFESTS.resources[0].resource_id
        instructor_id = DIRECTORY_MANIFESTS.instructors[0].instructor_id
        target_date = datetime.now(planning_domain.TEHRAN).date() + timedelta(days=1)
        payload: dict[str, object] = {
            "plan_date": target_date.isoformat(),
            "todos": [
                {"kind": "wake_up", "time": "06:30:00"},
                {"kind": "other", "text": "Be happy today"},
                {"kind": "sleep", "time": "23:00:00"},
                {"kind": "other", "text": "Dance class", "time": "18:00:00"},
            ],
            "blocks": [
                {
                    "start_time": "07:00:00",
                    "end_time": "07:10:00",
                    "kind": "activity",
                    "activity_type": "breakfast",
                    "note": "Breakfast",
                },
                {
                    "start_time": "07:11:00",
                    "end_time": "07:20:00",
                    "kind": "study",
                    "catalog_id": str(catalog_id),
                    "material": "supplementary_book_lesson",
                    "resource_ids": [str(resource_id)],
                    "note": "Study",
                },
                {
                    "start_time": "07:20:00",
                    "end_time": "07:30:00",
                    "kind": "review",
                    "catalog_id": str(catalog_id),
                    "material": "class_notes",
                    "note": "Review",
                },
                {
                    "start_time": "07:30:00",
                    "end_time": "07:40:00",
                    "kind": "video",
                    "catalog_id": str(catalog_id),
                    "instructor_ids": [str(instructor_id)],
                    "note": "Video",
                },
                {
                    "start_time": "07:40:00",
                    "end_time": "07:50:00",
                    "kind": "questions",
                    "catalog_id": str(catalog_id),
                    "question_type": "test",
                    "question_mode": "timed",
                    "question_origin": "supplementary_book_lesson",
                    "suggested_question_count": 10,
                    "resource_ids": [str(resource_id)],
                    "note": "Questions",
                },
            ],
        }
        student_headers = _headers(student_id, identity_domain.PlatformRole.USER)
        other_student_headers = _headers(
            other_student_id, identity_domain.PlatformRole.USER
        )
        counselor_headers = _headers(
            counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        other_headers = _headers(
            other_counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        admin_headers = _headers(admin_id, identity_domain.PlatformRole.ADMIN)
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                favorite_payload: dict[str, object] = {
                    "name": "  Morning template  ",
                    "todos": payload["todos"],
                    "blocks": payload["blocks"],
                }
                student_favorite = await client.post(
                    "/v1/study-planning/favorite-plans",
                    headers=student_headers,
                    json=favorite_payload,
                )
                assert student_favorite.status_code == 201, student_favorite.text
                student_favorite_id = student_favorite.json()["data"][
                    "favorite_plan_id"
                ]
                student_favorite_get = await client.get(
                    f"/v1/study-planning/favorite-plans/{student_favorite_id}",
                    headers=student_headers,
                )
                assert student_favorite_get.status_code == 200, (
                    student_favorite_get.text
                )
                student_favorite_list = await client.get(
                    "/v1/study-planning/favorite-plans",
                    headers=student_headers,
                )
                assert student_favorite_list.status_code == 200, (
                    student_favorite_list.text
                )

                favorite_created = await client.post(
                    "/v1/study-planning/favorite-plans",
                    headers=counselor_headers,
                    json=favorite_payload,
                )
                assert favorite_created.status_code == 201, favorite_created.text
                favorite = favorite_created.json()["data"]
                favorite_id = favorite["favorite_plan_id"]
                assert favorite["name"] == "Morning template"
                assert favorite["revision"] == 1
                assert favorite["blocks"][1]["resource_ids"] == [str(resource_id)]
                assert favorite["blocks"][3]["instructor_ids"] == [str(instructor_id)]
                assert favorite["blocks"][0]["start_time"] == "07:00:00"

                duplicate_created = await client.post(
                    "/v1/study-planning/favorite-plans",
                    headers=counselor_headers,
                    json=favorite_payload,
                )
                assert duplicate_created.status_code == 201, duplicate_created.text

                admin_created = await client.post(
                    "/v1/study-planning/favorite-plans",
                    headers=admin_headers,
                    json=favorite_payload,
                )
                assert admin_created.status_code == 201, admin_created.text

                cross_owner = await client.get(
                    f"/v1/study-planning/favorite-plans/{favorite_id}",
                    headers=other_headers,
                )
                assert cross_owner.status_code == 403
                missing_favorite = await client.get(
                    f"/v1/study-planning/favorite-plans/{uuid4()}",
                    headers=counselor_headers,
                )
                assert missing_favorite.status_code == 404

                invalid_favorite_payload: dict[str, object] = {
                    "name": "Invalid directory reference",
                    "todos": [],
                    "blocks": [
                        {
                            "start_time": "10:00:00",
                            "end_time": "11:00:00",
                            "kind": "study",
                            "catalog_id": str(uuid4()),
                            "material": "class_notes",
                        }
                    ],
                }
                invalid_favorite = await client.post(
                    "/v1/study-planning/favorite-plans",
                    headers=counselor_headers,
                    json=invalid_favorite_payload,
                )
                assert invalid_favorite.status_code == 404

                favorite_replacement_payload: dict[str, object] = {
                    "expected_revision": 1,
                    "name": "Updated template",
                    "todos": [{"kind": "wake_up", "time": "06:00:00"}],
                    "blocks": [
                        {
                            "start_time": "23:00:00",
                            "end_time": "00:00:00",
                            "kind": "activity",
                            "activity_type": "rest",
                        }
                    ],
                }
                student_replacement_payload: dict[str, object] = {
                    **favorite_replacement_payload,
                    "name": "Updated student template",
                }
                student_replaced_favorite = await client.put(
                    f"/v1/study-planning/favorite-plans/{student_favorite_id}",
                    headers=student_headers,
                    json=student_replacement_payload,
                )
                assert student_replaced_favorite.status_code == 200, (
                    student_replaced_favorite.text
                )
                student_cross_owner = await client.get(
                    f"/v1/study-planning/favorite-plans/{student_favorite_id}",
                    headers=counselor_headers,
                )
                assert student_cross_owner.status_code == 403
                other_student_cross_owner = await client.get(
                    f"/v1/study-planning/favorite-plans/{student_favorite_id}",
                    headers=other_student_headers,
                )
                assert other_student_cross_owner.status_code == 403
                admin_cross_owner = await client.get(
                    f"/v1/study-planning/favorite-plans/{student_favorite_id}",
                    headers=admin_headers,
                )
                assert admin_cross_owner.status_code == 403
                student_deleted_favorite = await client.delete(
                    f"/v1/study-planning/favorite-plans/{student_favorite_id}",
                    headers=student_headers,
                )
                assert student_deleted_favorite.status_code == 200, (
                    student_deleted_favorite.text
                )
                replaced_favorite = await client.put(
                    f"/v1/study-planning/favorite-plans/{favorite_id}",
                    headers=counselor_headers,
                    json=favorite_replacement_payload,
                )
                assert replaced_favorite.status_code == 200, replaced_favorite.text
                replaced_favorite_data = replaced_favorite.json()["data"]
                assert replaced_favorite_data["revision"] == 2
                assert replaced_favorite_data["blocks"][0]["end_time"] == "00:00:00"

                stale_favorite = await client.put(
                    f"/v1/study-planning/favorite-plans/{favorite_id}",
                    headers=counselor_headers,
                    json=favorite_replacement_payload,
                )
                assert stale_favorite.status_code == 409

                favorite_list = await client.get(
                    "/v1/study-planning/favorite-plans",
                    headers=counselor_headers,
                )
                assert favorite_list.status_code == 200, favorite_list.text
                favorite_items = favorite_list.json()["data"]["items"]
                assert favorite_items[0]["favorite_plan_id"] == favorite_id
                assert "todos" not in favorite_items[0]
                assert "blocks" not in favorite_items[0]

                old_limit = ENVS.STUDY_PLANNING.MAX_FAVORITE_PLANS
                ENVS.STUDY_PLANNING.MAX_FAVORITE_PLANS = 1
                try:
                    boundary_results = await asyncio.gather(
                        client.post(
                            "/v1/study-planning/favorite-plans",
                            headers=other_headers,
                            json=favorite_payload,
                        ),
                        client.post(
                            "/v1/study-planning/favorite-plans",
                            headers=other_headers,
                            json=favorite_payload,
                        ),
                    )
                finally:
                    ENVS.STUDY_PLANNING.MAX_FAVORITE_PLANS = old_limit
                assert sorted(
                    response.status_code for response in boundary_results
                ) == [
                    201,
                    409,
                ]

                deleted_favorite = await client.delete(
                    f"/v1/study-planning/favorite-plans/{favorite_id}",
                    headers=counselor_headers,
                )
                assert deleted_favorite.status_code == 200, deleted_favorite.text
                assert deleted_favorite.json()["data"] is None
                deleted_favorite_get = await client.get(
                    f"/v1/study-planning/favorite-plans/{favorite_id}",
                    headers=counselor_headers,
                )
                assert deleted_favorite_get.status_code == 404

                self_created = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=student_headers,
                    json=payload,
                )
                assert self_created.status_code == 201, self_created.text
                self_plan = self_created.json()["data"]
                original_block_id = self_plan["blocks"][1]["block_id"]
                original_todo_id = self_plan["todos"][0]["todo_id"]
                assert "timezone" not in self_plan
                assert "wake_at" not in self_plan
                assert "sleep_at" not in self_plan
                assert "wake_time" not in self_plan
                assert "sleep_time" not in self_plan
                assert "start_time" not in self_plan["blocks"][0]
                assert "end_time" not in self_plan["blocks"][0]
                assert [block["kind"] for block in self_plan["blocks"]] == [
                    "activity",
                    "study",
                    "review",
                    "video",
                    "questions",
                ]
                assert [todo["kind"] for todo in self_plan["todos"]] == [
                    "wake_up",
                    "other",
                    "sleep",
                    "other",
                ]
                assert self_plan["todos"][1]["scheduled_at"] is None

                own_detail = await client.get(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=student_headers,
                )
                assert own_detail.status_code == 200
                own_detail_data = own_detail.json()["data"]
                assert own_detail_data["plan_id"] == self_plan["plan_id"]
                assert all(todo["report"] is None for todo in own_detail_data["todos"])
                assert all(
                    block.get("report", block.get("result")) is None
                    for block in own_detail_data["blocks"]
                )
                counselor_detail = await client.get(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=counselor_headers,
                )
                assert counselor_detail.status_code == 403
                assert (
                    await client.get(
                        f"/v1/study-planning/plans/{self_plan['plan_id']}",
                        headers=admin_headers,
                    )
                ).status_code == 403
                assert (
                    await client.get(
                        f"/v1/study-planning/plans/{self_plan['plan_id']}",
                        headers=other_headers,
                    )
                ).status_code == 403

                counselor_self = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=counselor_headers,
                    json={
                        **payload,
                        "plan_date": (target_date + timedelta(days=3)).isoformat(),
                    },
                )
                assert counselor_self.status_code == 201, counselor_self.text
                counselor_self_id = counselor_self.json()["data"]["plan_id"]
                counselor_self_list = await client.get(
                    "/v1/study-planning/plans",
                    params={"date": (target_date + timedelta(days=3)).isoformat()},
                    headers=counselor_headers,
                )
                assert counselor_self_list.status_code == 200
                assert [
                    item["plan_id"]
                    for item in counselor_self_list.json()["data"]["items"]
                ] == [counselor_self_id]
                assert (
                    await client.get(
                        f"/v1/study-planning/plans/{counselor_self_id}",
                        headers=counselor_headers,
                    )
                ).status_code == 200
                counselor_self_replaced = await client.put(
                    f"/v1/study-planning/plans/{counselor_self_id}",
                    headers=counselor_headers,
                    json={
                        "expected_revision": 1,
                        "todos": [{"kind": "other", "text": "Counselor self"}],
                    },
                )
                assert counselor_self_replaced.status_code == 200
                counselor_self_deleted = await client.delete(
                    f"/v1/study-planning/plans/{counselor_self_id}",
                    headers=counselor_headers,
                )
                assert counselor_self_deleted.status_code == 200

                admin_self = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=admin_headers,
                    json={
                        **payload,
                        "plan_date": (target_date + timedelta(days=4)).isoformat(),
                    },
                )
                assert admin_self.status_code == 201, admin_self.text
                admin_self_id = admin_self.json()["data"]["plan_id"]
                assert (
                    await client.get(
                        f"/v1/study-planning/plans/{admin_self_id}",
                        headers=admin_headers,
                    )
                ).status_code == 200
                assert (
                    await client.delete(
                        f"/v1/study-planning/plans/{admin_self_id}",
                        headers=admin_headers,
                    )
                ).status_code == 200
                admin_student = await client.post(
                    f"/v1/study-planning/students/{other_student_id}/plans",
                    headers=admin_headers,
                    json={
                        **payload,
                        "plan_date": (target_date + timedelta(days=5)).isoformat(),
                    },
                )
                assert admin_student.status_code == 201, admin_student.text
                admin_student_id = admin_student.json()["data"]["plan_id"]
                admin_student_list = await client.get(
                    f"/v1/study-planning/students/{other_student_id}/plans",
                    params={"date": (target_date + timedelta(days=5)).isoformat()},
                    headers=admin_headers,
                )
                assert admin_student_list.status_code == 200
                assert [
                    item["plan_id"]
                    for item in admin_student_list.json()["data"]["items"]
                ] == [admin_student_id]
                assert (
                    await client.get(
                        f"/v1/study-planning/plans/{admin_student_id}",
                        headers=admin_headers,
                    )
                ).status_code == 200
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(StudentRelationModel)
                        .where(StudentRelationModel.student_id == other_student_id)
                        .values(
                            {
                                StudentRelationModel.assigned_counselor_id: counselor_id,
                                StudentRelationModel.assigned_at: now,
                            }
                        )
                    )
                admin_student_replaced = await client.put(
                    f"/v1/study-planning/plans/{admin_student_id}",
                    headers=admin_headers,
                    json={
                        "expected_revision": 1,
                        "todos": [{"kind": "other", "text": "Admin student"}],
                    },
                )
                assert admin_student_replaced.status_code == 403
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(StudentRelationModel)
                        .where(StudentRelationModel.student_id == other_student_id)
                        .values(
                            {
                                StudentRelationModel.assigned_counselor_id: admin_id,
                                StudentRelationModel.assigned_at: now,
                            }
                        )
                    )
                admin_student_replaced = await client.put(
                    f"/v1/study-planning/plans/{admin_student_id}",
                    headers=admin_headers,
                    json={
                        "expected_revision": 1,
                        "todos": [{"kind": "other", "text": "Admin student"}],
                    },
                )
                assert admin_student_replaced.status_code == 200
                assert (
                    await client.delete(
                        f"/v1/study-planning/plans/{admin_student_id}",
                        headers=admin_headers,
                    )
                ).status_code == 200
                assert (
                    await client.get(
                        f"/v1/study-planning/plans/{uuid4()}",
                        headers=student_headers,
                    )
                ).status_code == 404

                duplicate = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=student_headers,
                    json=payload,
                )
                assert duplicate.status_code == 409
                race_payload: dict[str, object] = {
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
                raced_plan = next(
                    response.json()["data"]
                    for response in race_results
                    if response.status_code == 201
                )
                concurrent_replacements = await asyncio.gather(
                    client.put(
                        f"/v1/study-planning/plans/{raced_plan['plan_id']}",
                        headers=student_headers,
                        json={
                            "expected_revision": 1,
                            "todos": [{"kind": "other", "text": "Device one"}],
                        },
                    ),
                    client.put(
                        f"/v1/study-planning/plans/{raced_plan['plan_id']}",
                        headers=student_headers,
                        json={
                            "expected_revision": 1,
                            "todos": [{"kind": "other", "text": "Device two"}],
                        },
                    ),
                )
                assert sorted(
                    response.status_code for response in concurrent_replacements
                ) == [200, 409], [
                    (response.status_code, response.text)
                    for response in concurrent_replacements
                ]
                replacement_winner = next(
                    response.json()["data"]
                    for response in concurrent_replacements
                    if response.status_code == 200
                )
                raced_detail = await client.get(
                    f"/v1/study-planning/plans/{raced_plan['plan_id']}",
                    headers=student_headers,
                )
                assert raced_detail.status_code == 200
                assert (
                    raced_detail.json()["data"]["plan_id"]
                    == replacement_winner["plan_id"]
                )
                assert raced_detail.json()["data"]["revision"] == 2

                inactive_catalog_id = DIRECTORY_MANIFESTS.catalog[-1].item_id
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.text(
                            "UPDATE learning_directory_catalog_items "
                            "SET is_active = false, deleted_at = :now, updated_at = :now "
                            "WHERE id = :catalog_id"
                        ),
                        {"catalog_id": inactive_catalog_id, "now": now},
                    )
                invalid_catalog_payload: dict[str, object] = {
                    "plan_date": target_date.isoformat(),
                    "blocks": [
                        {
                            "start_time": "07:00:00",
                            "end_time": "08:00:00",
                            "kind": "study",
                            "catalog_id": str(uuid4()),
                            "material": "textbook",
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

                inactive_catalog = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json={
                        **invalid_catalog_payload,
                        "blocks": [
                            {
                                "start_time": "07:00:00",
                                "end_time": "08:00:00",
                                "kind": "study",
                                "catalog_id": str(inactive_catalog_id),
                                "material": "textbook",
                            }
                        ],
                    },
                )
                assert inactive_catalog.status_code == 404

                invalid_resource_payload: dict[str, object] = {
                    **invalid_catalog_payload,
                    "blocks": [
                        {
                            "start_time": "07:00:00",
                            "end_time": "08:00:00",
                            "kind": "study",
                            "catalog_id": str(catalog_id),
                            "material": "supplementary_book_lesson",
                            "resource_ids": [str(uuid4())],
                        }
                    ],
                }
                invalid_resource = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json=invalid_resource_payload,
                )
                assert invalid_resource.status_code == 404

                invalid_instructor_payload: dict[str, object] = {
                    **invalid_catalog_payload,
                    "blocks": [
                        {
                            "start_time": "07:00:00",
                            "end_time": "08:00:00",
                            "kind": "video",
                            "catalog_id": str(catalog_id),
                            "instructor_ids": [str(uuid4())],
                        }
                    ],
                }
                invalid_instructor = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json=invalid_instructor_payload,
                )
                assert invalid_instructor.status_code == 404

                duplicate_resource_payload: dict[str, object] = {
                    **invalid_catalog_payload,
                    "blocks": [
                        {
                            "start_time": "07:00:00",
                            "end_time": "08:00:00",
                            "kind": "review",
                            "catalog_id": str(catalog_id),
                            "material": "supplementary_book_lesson",
                            "resource_ids": [str(resource_id), str(resource_id)],
                        }
                    ],
                }
                duplicate_resource = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json=duplicate_resource_payload,
                )
                assert duplicate_resource.status_code == 400

                overlapping_payload: dict[str, object] = {
                    "plan_date": target_date.isoformat(),
                    "blocks": [
                        {
                            "start_time": "07:00:00",
                            "end_time": "07:40:00",
                            "kind": "activity",
                            "activity_type": "rest",
                        },
                        {
                            "start_time": "07:30:00",
                            "end_time": "08:00:00",
                            "kind": "study",
                            "catalog_id": str(catalog_id),
                            "material": "textbook",
                        },
                    ],
                }
                overlap = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json=overlapping_payload,
                )
                assert overlap.status_code == 400

                duplicate_wake = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json={
                        "plan_date": target_date.isoformat(),
                        "todos": [
                            {"kind": "wake_up", "time": "06:00:00"},
                            {"kind": "wake_up", "time": "07:00:00"},
                        ],
                    },
                )
                assert duplicate_wake.status_code == 400

                malformed_todo = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json={
                        "plan_date": target_date.isoformat(),
                        "todos": [{"kind": "other", "time": "09:00:00"}],
                    },
                )
                assert malformed_todo.status_code == 422

                empty_plan = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json={"plan_date": target_date.isoformat()},
                )
                assert empty_plan.status_code == 400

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
                counselor_todo_id = counselor_plan["todos"][0]["todo_id"]
                listed = await client.get(
                    "/v1/study-planning/plans",
                    params={"date": target_date.isoformat()},
                    headers=student_headers,
                )
                assert listed.status_code == 200
                listed_ids = {
                    item["plan_id"] for item in listed.json()["data"]["items"]
                }
                assert self_plan["plan_id"] in listed_ids
                assert counselor_plan_id not in listed_ids

                counselor_listed = await client.get(
                    "/v1/study-planning/plans",
                    params={"date": target_date.isoformat(), "source": "counselor"},
                    headers=student_headers,
                )
                assert counselor_listed.status_code == 200
                counselor_listed_ids = {
                    item["plan_id"] for item in counselor_listed.json()["data"]["items"]
                }
                assert counselor_plan_id in counselor_listed_ids
                assert self_plan["plan_id"] not in counselor_listed_ids

                student_counselor_detail = await client.get(
                    f"/v1/study-planning/plans/{counselor_plan_id}",
                    headers=student_headers,
                )
                assert student_counselor_detail.status_code == 200
                assert (
                    student_counselor_detail.json()["data"]["plan_id"]
                    == counselor_plan_id
                )

                todo_only = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json={
                        "plan_date": (target_date + timedelta(days=1)).isoformat(),
                        "todos": [{"kind": "other", "text": "Stay curious"}],
                    },
                )
                assert todo_only.status_code == 201, todo_only.text
                assert todo_only.json()["data"]["blocks"] == []

                weekly_params: dict[str, list[str]] = {
                    "date": [
                        target_date.isoformat(),
                        (target_date + timedelta(days=1)).isoformat(),
                        target_date.isoformat(),
                    ]
                }
                weekly = await client.get(
                    "/v1/study-planning/plans",
                    params=weekly_params,
                    headers=student_headers,
                )
                assert weekly.status_code == 200, weekly.text
                weekly_items = weekly.json()["data"]["items"]
                assert len(weekly_items) == 2
                assert [item["plan_date"] for item in weekly_items] == [
                    target_date.isoformat(),
                    (target_date + timedelta(days=1)).isoformat(),
                ]
                assert all(
                    set(item) == {"plan_id", "plan_date", "source", "blocks"}
                    for item in weekly_items
                )
                assert all("todos" not in item for item in weekly_items)
                summary_with_blocks = next(
                    item
                    for item in weekly_items
                    if item["plan_id"] == self_plan["plan_id"]
                )
                assert [block["kind"] for block in summary_with_blocks["blocks"]] == [
                    "activity",
                    "study",
                    "review",
                    "video",
                    "questions",
                ]
                for block in summary_with_blocks["blocks"]:
                    common_keys = {"starts_at", "ends_at", "kind"}
                    if block["kind"] in {
                        "study",
                        "review",
                        "video",
                        "questions",
                    }:
                        assert set(block) == common_keys | {"catalog_id"}
                        assert block["catalog_id"] == str(catalog_id)
                    elif block["kind"] == "activity":
                        assert set(block) == common_keys | {"activity_type"}
                        assert block["activity_type"] == "breakfast"
                    else:
                        assert set(block) == common_keys
                assert all(
                    item["plan_id"] != todo_only.json()["data"]["plan_id"]
                    for item in weekly_items
                )

                counselor_weekly = await client.get(
                    f"/v1/study-planning/students/{student_id}/plans",
                    params=weekly_params,
                    headers=counselor_headers,
                )
                assert counselor_weekly.status_code == 200
                counselor_weekly_ids = {
                    item["plan_id"] for item in counselor_weekly.json()["data"]["items"]
                }
                assert counselor_plan_id in counselor_weekly_ids
                assert todo_only.json()["data"]["plan_id"] in counselor_weekly_ids
                assert self_plan["plan_id"] not in counselor_weekly_ids
                assert (
                    await client.get(
                        f"/v1/study-planning/students/{student_id}/plans",
                        params=weekly_params,
                        headers=other_headers,
                    )
                ).status_code == 403

                forbidden_replace = await client.put(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=counselor_headers,
                    json={
                        "expected_revision": 1,
                        "todos": payload["todos"],
                        "blocks": payload["blocks"],
                    },
                )
                assert forbidden_replace.status_code == 403

                replacement_blocks: list[dict[str, object]] = [
                    {
                        "start_time": "07:00:00",
                        "end_time": "07:05:00",
                        "kind": "activity",
                        "activity_type": "rest",
                    },
                    {
                        "start_time": "07:10:00",
                        "end_time": "07:20:00",
                        "kind": "study",
                        "catalog_id": str(catalog_id),
                        "material": "supplementary_book_lesson",
                        "resource_ids": [str(resource_id)],
                    },
                    {
                        "start_time": "07:20:00",
                        "end_time": "07:30:00",
                        "kind": "review",
                        "catalog_id": str(catalog_id),
                        "material": "class_notes",
                    },
                    {
                        "start_time": "07:30:00",
                        "end_time": "07:40:00",
                        "kind": "video",
                        "catalog_id": str(catalog_id),
                    },
                    {
                        "start_time": "07:40:00",
                        "end_time": "08:00:00",
                        "kind": "questions",
                        "catalog_id": str(catalog_id),
                        "question_type": "descriptive",
                        "question_mode": "practice",
                        "question_origin": "exam_questions",
                    },
                ]
                replacement_todos: list[dict[str, object]] = [
                    {"kind": "other", "text": "First untimed todo"},
                    {
                        "kind": "other",
                        "text": "Second timed todo",
                        "time": "12:00:00",
                    },
                ]
                plan_replacement_payload: dict[str, object] = {
                    "expected_revision": 1,
                    "todos": replacement_todos,
                    "blocks": replacement_blocks,
                }
                replaced = await client.put(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=student_headers,
                    json=plan_replacement_payload,
                )
                assert replaced.status_code == 200, replaced.text
                assert replaced.json()["data"]["revision"] == 2
                replaced_blocks = replaced.json()["data"]["blocks"]
                replaced_todos = replaced.json()["data"]["todos"]
                assert [todo["text"] for todo in replaced_todos] == [
                    "First untimed todo",
                    "Second timed todo",
                ]
                assert all(todo["kind"] == "other" for todo in replaced_todos)
                activity_block_id = replaced_blocks[0]["block_id"]
                learning_block_ids: dict[str, str] = {
                    block["kind"]: block["block_id"]
                    for block in replaced_blocks
                    if block["kind"] in {"study", "review", "video", "questions"}
                }
                block_id = learning_block_ids["study"]
                questions_block_id = learning_block_ids["questions"]
                assert "catalog_id" not in replaced_blocks[0]

                async with session_maker() as session:
                    base_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_blocks WHERE plan_id = :plan_id"
                        ),
                        {"plan_id": UUID(self_plan["plan_id"])},
                    )
                    activity_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_blocks "
                            "WHERE id = :block_id "
                            "AND details->>'activity_type' IS NOT NULL"
                        ),
                        {"block_id": UUID(activity_block_id)},
                    )
                    learning_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_blocks "
                            "WHERE plan_id = :plan_id "
                            "AND kind IN ('STUDY', 'REVIEW', 'VIDEO', 'QUESTIONS')"
                        ),
                        {"plan_id": UUID(self_plan["plan_id"])},
                    )
                    replaced_detail_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_blocks WHERE id = :block_id"
                        ),
                        {"block_id": UUID(original_block_id)},
                    )
                    replaced_todo_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_todos WHERE id = :todo_id"
                        ),
                        {"todo_id": UUID(original_todo_id)},
                    )
                    todo_texts = tuple(
                        (
                            await session.scalars(
                                sa.text(
                                    "SELECT text FROM study_plan_todos "
                                    "WHERE plan_id = :plan_id ORDER BY position"
                                ),
                                {"plan_id": UUID(self_plan["plan_id"])},
                            )
                        ).all()
                    )
                    resource_count = await session.scalar(
                        sa.text(
                            "SELECT jsonb_array_length(details->'resource_ids') "
                            "FROM study_plan_blocks WHERE id = :block_id"
                        ),
                        {"block_id": UUID(block_id)},
                    )
                    instructor_count = await session.scalar(
                        sa.text(
                            "SELECT jsonb_array_length(details->'instructor_ids') "
                            "FROM study_plan_blocks WHERE id = :block_id"
                        ),
                        {"block_id": UUID(learning_block_ids["video"])},
                    )
                    old_detail_table = await session.scalar(
                        sa.text("SELECT to_regclass('study_plan_learning_blocks')")
                    )
                    semantic_column_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM information_schema.columns "
                            "WHERE table_schema = current_schema() "
                            "AND table_name = 'study_plan_blocks' "
                            "AND column_name IN ('note', 'activity_type', 'catalog_id', "
                            "'material', 'question_type', 'question_mode', "
                            "'question_origin', 'suggested_question_count')"
                        )
                    )
                    question_details = await session.scalar(
                        sa.text(
                            "SELECT details FROM study_plan_blocks WHERE id = :block_id"
                        ),
                        {"block_id": UUID(learning_block_ids["questions"])},
                    )
                    assert base_count == 5
                assert activity_count == 1
                assert learning_count == 4
                assert replaced_detail_count == 0
                assert replaced_todo_count == 0
                assert todo_texts == (
                    "First untimed todo",
                    "Second timed todo",
                )
                assert resource_count == 1
                assert instructor_count == 0
                assert old_detail_table is None
                assert semantic_column_count == 0
                assert question_details == {
                    "catalog_id": str(catalog_id),
                    "question_type": "descriptive",
                    "question_mode": "practice",
                    "question_origin": "exam_questions",
                    "suggested_question_count": None,
                    "resource_ids": [],
                    "note": None,
                }

                stale = await client.put(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=student_headers,
                    json={
                        "expected_revision": 1,
                        "todos": payload["todos"],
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
                            "SELECT count(*) FROM study_plan_blocks "
                            "WHERE id = :block_id "
                            "AND details->>'activity_type' IS NOT NULL"
                        ),
                        {"block_id": UUID(counselor_block_id)},
                    )
                    deleted_todo_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM study_plan_todos WHERE id = :todo_id"
                        ),
                        {"todo_id": UUID(counselor_todo_id)},
                    )
                assert deleted_base_count == 0
                assert deleted_detail_count == 0
                assert deleted_todo_count == 0

                deletion_race_plan = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=student_headers,
                    json={
                        "plan_date": (target_date + timedelta(days=2)).isoformat(),
                        "todos": [{"kind": "other", "text": "Delete me once"}],
                    },
                )
                assert deletion_race_plan.status_code == 201
                deletion_race_plan_id = deletion_race_plan.json()["data"]["plan_id"]
                concurrent_deletions = await asyncio.gather(
                    client.delete(
                        f"/v1/study-planning/plans/{deletion_race_plan_id}",
                        headers=student_headers,
                    ),
                    client.delete(
                        f"/v1/study-planning/plans/{deletion_race_plan_id}",
                        headers=student_headers,
                    ),
                )
                assert sorted(
                    response.status_code for response in concurrent_deletions
                ) == [200, 404]
                async with session_maker() as session:
                    deletion_event_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type = :event_type "
                            "AND payload -> 'data' ->> 'plan_id' = :plan_id"
                        ),
                        {
                            "event_type": event_type_for(
                                planning_domain.StudyPlanDeleted
                            ),
                            "plan_id": deletion_race_plan_id,
                        },
                    )
                assert deletion_event_count == 1

                room = await client.post(
                    "/v1/study/rooms",
                    headers=student_headers,
                    json={
                        "name": "Planned study room",
                        "image": "planned-study-room.png",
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

                mutually_exclusive_start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(catalog_id),
                        "plan_block_id": block_id,
                    },
                )
                assert mutually_exclusive_start.status_code == 422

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
                        "todos": payload["todos"],
                        "blocks": payload["blocks"],
                    },
                )
                assert frozen_edit.status_code == 409
                monkeypatch.setattr(
                    study_services,
                    "_now",
                    lambda: datetime.combine(
                        target_date, time(7, 2), planning_domain.TEHRAN
                    ).astimezone(UTC),
                )
                activity_start = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={
                        "mode": "open_ended",
                        "plan_block_id": activity_block_id,
                    },
                )
                assert activity_start.status_code == 409
                learning_starts = (
                    ("study", time(7, 19)),
                    ("review", time(7, 29)),
                    ("video", time(7, 39)),
                    ("questions", time(7, 59)),
                )
                for index, (kind, local_time) in enumerate(learning_starts):
                    monkeypatch.setattr(
                        study_services,
                        "_now",
                        lambda value=local_time: datetime.combine(
                            target_date, value, planning_domain.TEHRAN
                        ).astimezone(UTC),
                    )
                    planned_block_id = learning_block_ids[kind]
                    started = await client.post(
                        f"/v1/study/rooms/{room_id}/sessions",
                        headers=student_headers,
                        json={
                            "mode": "open_ended",
                            "plan_block_id": planned_block_id,
                        },
                    )
                    assert started.status_code == 201, started.text
                    session_id = started.json()["data"]["session_id"]
                    active = await client.get(
                        "/v1/study/sessions/active", headers=student_headers
                    )
                    assert active.json()["data"]["plan_block_id"] == planned_block_id
                    assert active.json()["data"]["catalog_id"] == str(catalog_id)
                    if index == 0:
                        active_conflict = await client.post(
                            f"/v1/study/rooms/{room_id}/sessions",
                            headers=student_headers,
                            json={
                                "mode": "open_ended",
                                "plan_block_id": planned_block_id,
                            },
                        )
                        assert active_conflict.status_code == 409
                    completed = await client.post(
                        f"/v1/study/sessions/{session_id}/complete",
                        headers=student_headers,
                    )
                    assert completed.status_code == 200
                    if index == 0:
                        repeated = await client.post(
                            f"/v1/study/rooms/{room_id}/sessions",
                            headers=student_headers,
                            json={
                                "mode": "open_ended",
                                "plan_block_id": planned_block_id,
                            },
                        )
                        assert repeated.status_code == 201
                        monkeypatch.setattr(
                            study_services,
                            "_now",
                            lambda: datetime.combine(
                                target_date, time(7, 21), planning_domain.TEHRAN
                            ).astimezone(UTC),
                        )
                        completed_after_end = await client.post(
                            f"/v1/study/sessions/"
                            f"{repeated.json()['data']['session_id']}/complete",
                            headers=student_headers,
                        )
                        assert completed_after_end.status_code == 200

                monkeypatch.setattr(
                    study_services,
                    "_now",
                    lambda: datetime.combine(
                        target_date, time(8), planning_domain.TEHRAN
                    ).astimezone(UTC),
                )
                outside_window = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={
                        "mode": "open_ended",
                        "plan_block_id": learning_block_ids["questions"],
                    },
                )
                assert outside_window.status_code == 409

                generic = await client.post(
                    f"/v1/study/rooms/{room_id}/sessions",
                    headers=student_headers,
                    json={
                        "mode": "open_ended",
                        "catalog_id": str(catalog_id),
                    },
                )
                assert generic.status_code == 201

                reporting_at = datetime.combine(
                    target_date, time(9), planning_domain.TEHRAN
                ).astimezone(UTC)
                monkeypatch.setattr(report_services, "utc_now", lambda: reporting_at)
                monkeypatch.setattr(study_services, "_now", lambda: reporting_at)
                todo_reported = await client.put(
                    f"/v1/study-planning/todos/{replaced_todos[0]['todo_id']}/report",
                    headers=student_headers,
                    json={"completed": False, "note": "Not yet"},
                )
                assert todo_reported.status_code == 200, todo_reported.text
                assert (
                    await client.put(
                        "/v1/study-planning/todos/"
                        f"{replaced_todos[0]['todo_id']}/report",
                        headers=other_headers,
                        json={"completed": True},
                    )
                ).status_code == 403
                assert (
                    await client.put(
                        "/v1/study-planning/todos/"
                        f"{replaced_todos[0]['todo_id']}/report",
                        headers=admin_headers,
                        json={"completed": True},
                    )
                ).status_code == 403
                assert (
                    await client.put(
                        "/v1/study-planning/todos/"
                        f"{replaced_todos[0]['todo_id']}/report",
                        headers=counselor_headers,
                        json={"completed": True},
                    )
                ).status_code == 403

                premature_at = datetime.combine(
                    target_date, time(7, 4), planning_domain.TEHRAN
                ).astimezone(UTC)
                monkeypatch.setattr(report_services, "utc_now", lambda: premature_at)
                premature_activity = await client.put(
                    f"/v1/study-planning/activity-blocks/{activity_block_id}/report",
                    headers=student_headers,
                    json={"completed": True, "note": "Early"},
                )
                assert premature_activity.status_code == 409
                premature_questions = await client.put(
                    f"/v1/study-planning/question-blocks/{questions_block_id}/report",
                    headers=student_headers,
                    json={
                        "actual_question_count": 12,
                        "wrong_question_count": 2,
                        "unanswered_question_count": 1,
                        "wrong_reason": "carelessness",
                        "unanswered_reason": "time_shortage",
                    },
                )
                assert premature_questions.status_code == 409
                premature_learning = await client.put(
                    f"/v1/study-planning/learning-blocks/{block_id}/report",
                    headers=student_headers,
                    json={"incomplete_reason": "fatigue"},
                )
                assert premature_learning.status_code == 409
                monkeypatch.setattr(report_services, "utc_now", lambda: reporting_at)

                assert (
                    await client.put(
                        f"/v1/study-planning/activity-blocks/{activity_block_id}/report",
                        headers=counselor_headers,
                        json={"completed": True},
                    )
                ).status_code == 403

                activity_reported = await client.put(
                    f"/v1/study-planning/activity-blocks/{activity_block_id}/report",
                    headers=student_headers,
                    json={"completed": True, "note": "Done"},
                )
                assert activity_reported.status_code == 200, activity_reported.text
                question_result = await client.put(
                    f"/v1/study-planning/question-blocks/{questions_block_id}/report",
                    headers=student_headers,
                    json={
                        "actual_question_count": 12,
                        "wrong_question_count": 2,
                        "unanswered_question_count": 1,
                        "wrong_reason": "carelessness",
                        "unanswered_reason": "time_shortage",
                        "note": "Question result",
                    },
                )
                assert question_result.status_code == 200, question_result.text
                assert question_result.json()["data"]["correct_question_count"] == 9
                assert question_result.json()["data"]["completed"] is True
                invalid_question_result = await client.put(
                    f"/v1/study-planning/question-blocks/{questions_block_id}/report",
                    headers=student_headers,
                    json={
                        "actual_question_count": 0,
                        "wrong_question_count": 0,
                        "unanswered_question_count": 0,
                        "wrong_reason": "carelessness",
                    },
                )
                assert invalid_question_result.status_code == 400

                activity_as_learning = await client.put(
                    f"/v1/study-planning/learning-blocks/{activity_block_id}/report",
                    headers=student_headers,
                    json={"incomplete_reason": "fatigue"},
                )
                assert activity_as_learning.status_code == 404

                assert (
                    await client.put(
                        f"/v1/study-planning/learning-blocks/{block_id}/report",
                        headers=counselor_headers,
                        json={"incomplete_reason": "fatigue"},
                    )
                ).status_code == 403

                other_without_note = await client.put(
                    f"/v1/study-planning/learning-blocks/{block_id}/report",
                    headers=student_headers,
                    json={"incomplete_reason": "other"},
                )
                assert other_without_note.status_code == 400

                learning_reported = await client.put(
                    f"/v1/study-planning/learning-blocks/{block_id}/report",
                    headers=student_headers,
                    json={
                        "incomplete_reason": "other",
                        "incomplete_reason_other_note": "Custom reason note",
                        "note": "General study note",
                    },
                )
                assert learning_reported.status_code == 200, learning_reported.text
                learning_data = learning_reported.json()["data"]
                assert learning_data["incomplete_reason"] == "other"
                assert (
                    learning_data["incomplete_reason_other_note"]
                    == "Custom reason note"
                )
                assert learning_data["note"] == "General study note"

                empty_progress_block_id = uuid4()
                progress = await client.post(
                    "/v1/study/planned-block-progress/query",
                    headers=student_headers,
                    json={"block_ids": [block_id, str(empty_progress_block_id)]},
                )
                assert progress.status_code == 200, progress.text
                assert [
                    item["plan_block_id"] for item in progress.json()["data"]["items"]
                ] == [
                    block_id,
                    str(empty_progress_block_id),
                ]
                assert progress.json()["data"]["items"][0]["completed_seconds"] == 120
                assert progress.json()["data"]["items"][1]["completed_seconds"] == 0
                counselor_progress = await client.post(
                    f"/v1/study/students/{student_id}/planned-block-progress/query",
                    headers=counselor_headers,
                    json={"block_ids": [block_id]},
                )
                assert counselor_progress.status_code == 200
                assert (
                    await client.post(
                        f"/v1/study/students/{student_id}/planned-block-progress/query",
                        headers=other_headers,
                        json={"block_ids": [block_id]},
                    )
                ).status_code == 403
                monkeypatch.setattr(
                    report_services,
                    "utc_now",
                    lambda: datetime.combine(
                        target_date + timedelta(days=1),
                        time.min,
                        planning_domain.TEHRAN,
                    ).astimezone(UTC),
                )
                closed_todo_report = await client.put(
                    f"/v1/study-planning/todos/{replaced_todos[0]['todo_id']}/report",
                    headers=student_headers,
                    json={"completed": True},
                )
                assert closed_todo_report.status_code == 409
                reported_detail = await client.get(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=student_headers,
                )
                assert reported_detail.status_code == 200
                reported_data = reported_detail.json()["data"]
                assert reported_data["todos"][0]["report"]["completed"] is False
                assert reported_data["blocks"][0]["report"]["completed"] is True
                assert (
                    reported_data["blocks"][1]["report"]["incomplete_reason"] == "other"
                )
                assert (
                    reported_data["blocks"][1]["report"]["incomplete_reason_other_note"]
                    == "Custom reason note"
                )
                questions_report = reported_data["blocks"][-1]["report"]
                assert questions_report["learning"] is None
                assert questions_report["question_result"]["completed"] is True

                counselor_plan = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=counselor_headers,
                    json={
                        "plan_date": (target_date + timedelta(days=2)).isoformat(),
                        "todos": [
                            {"kind": "other", "text": "Counselor self todo"},
                        ],
                        "blocks": [
                            {
                                "start_time": "08:00:00",
                                "end_time": "09:00:00",
                                "kind": "activity",
                                "activity_type": "school",
                            }
                        ],
                    },
                )
                assert counselor_plan.status_code == 201
                c_data = counselor_plan.json()["data"]
                c_todo_id = c_data["todos"][0]["todo_id"]
                c_block_id = c_data["blocks"][0]["block_id"]

                c_reporting_at = datetime.combine(
                    target_date + timedelta(days=2), time(10), planning_domain.TEHRAN
                ).astimezone(UTC)
                monkeypatch.setattr(report_services, "utc_now", lambda: c_reporting_at)

                c_todo_reported = await client.put(
                    f"/v1/study-planning/todos/{c_todo_id}/report",
                    headers=counselor_headers,
                    json={"completed": True, "note": "Done by counselor"},
                )
                assert c_todo_reported.status_code == 200

                c_block_reported = await client.put(
                    f"/v1/study-planning/activity-blocks/{c_block_id}/report",
                    headers=counselor_headers,
                    json={"completed": True, "note": "Done block by counselor"},
                )
                assert c_block_reported.status_code == 200

                assert (
                    await client.put(
                        f"/v1/study-planning/todos/{c_todo_id}/report",
                        headers=student_headers,
                        json={"completed": False},
                    )
                ).status_code == 403

                assert (
                    await client.put(
                        f"/v1/study-planning/todos/{c_todo_id}/report",
                        headers=admin_headers,
                        json={"completed": False},
                    )
                ).status_code == 403

                async with session_maker() as session:
                    explained = await session.execute(
                        sa.text(
                            "EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM study_plans "
                            "WHERE student_id = :student_id AND plan_date = :plan_date"
                        ),
                        {"student_id": student_id, "plan_date": target_date},
                    )
                    assert explained.all()
                    todo_explained = await session.execute(
                        sa.text(
                            "EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM study_plan_todos "
                            "WHERE plan_id = :plan_id ORDER BY position"
                        ),
                        {"plan_id": UUID(self_plan["plan_id"])},
                    )
                    assert todo_explained.all()

                curriculum_change_plan = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=student_headers,
                    json={
                        "plan_date": (target_date + timedelta(days=10)).isoformat(),
                        "todos": [{"kind": "other", "text": "Keep history"}],
                    },
                )
                assert curriculum_change_plan.status_code == 201
                curriculum_change_plan_id = curriculum_change_plan.json()["data"][
                    "plan_id"
                ]
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(ProfileModel)
                        .where(ProfileModel.user_id == student_id)
                        .values(
                            {
                                ProfileModel.curriculum_id: identity_domain.CurriculumId(
                                    unrelated_curriculum_id
                                )
                            }
                        )
                    )

                irrelevant_replacement = await client.put(
                    f"/v1/study-planning/plans/{curriculum_change_plan_id}",
                    headers=student_headers,
                    json={
                        "expected_revision": 1,
                        "blocks": payload["blocks"],
                    },
                )
                assert irrelevant_replacement.status_code == 404
                irrelevant_self_plan = await client.post(
                    "/v1/study-planning/plans/self",
                    headers=student_headers,
                    json={
                        **payload,
                        "plan_date": (target_date + timedelta(days=11)).isoformat(),
                    },
                )
                assert irrelevant_self_plan.status_code == 404
                irrelevant_counselor_plan = await client.post(
                    f"/v1/study-planning/students/{student_id}/plans",
                    headers=counselor_headers,
                    json={
                        **payload,
                        "plan_date": (target_date + timedelta(days=12)).isoformat(),
                    },
                )
                assert irrelevant_counselor_plan.status_code == 404
                retained_plan = await client.get(
                    f"/v1/study-planning/plans/{self_plan['plan_id']}",
                    headers=student_headers,
                )
                assert retained_plan.status_code == 200

                schema = app.openapi()
                block_input_schema = schema["components"]["schemas"]["PlanBlockIn"]
                block_output_schema = schema["components"]["schemas"]["PlanBlockOut"]
                todo_input_schema = schema["components"]["schemas"]["PlanTodoIn"]
                todo_output_schema = schema["components"]["schemas"]["PlanTodoOut"]
                summary_block_schema = schema["components"]["schemas"][
                    "PlanBlockSummaryOut"
                ]
                assert len(block_input_schema["oneOf"]) == 5
                assert block_input_schema["discriminator"]["propertyName"] == "kind"
                assert len(block_output_schema["oneOf"]) == 5
                assert block_output_schema["discriminator"]["propertyName"] == "kind"
                assert len(todo_input_schema["oneOf"]) == 3
                assert todo_input_schema["discriminator"]["propertyName"] == "kind"
                assert len(todo_output_schema["oneOf"]) == 3
                assert todo_output_schema["discriminator"]["propertyName"] == "kind"
                assert len(summary_block_schema["oneOf"]) == 2
                assert summary_block_schema["discriminator"]["propertyName"] == "kind"
                expected_responses: dict[tuple[str, str], set[str]] = {
                    ("/v1/study-planning/plans/self", "post"): {
                        "201",
                        "400",
                        "401",
                        "404",
                        "409",
                        "422",
                    },
                    ("/v1/study-planning/students/{student_id}/plans", "post"): {
                        "201",
                        "400",
                        "401",
                        "403",
                        "404",
                        "409",
                        "422",
                    },
                    ("/v1/study-planning/plans", "get"): {
                        "200",
                        "401",
                        "422",
                    },
                    ("/v1/study-planning/students/{student_id}/plans", "get"): {
                        "200",
                        "401",
                        "403",
                        "422",
                    },
                    (
                        "/v1/study-planning/students/future-plan-status/query",
                        "post",
                    ): {"200", "401", "403", "422"},
                    ("/v1/study-planning/plans/{plan_id}", "get"): {
                        "200",
                        "401",
                        "403",
                        "404",
                        "422",
                    },
                    ("/v1/study-planning/plans/{plan_id}", "put"): {
                        "200",
                        "400",
                        "401",
                        "403",
                        "404",
                        "409",
                        "422",
                    },
                    ("/v1/study-planning/plans/{plan_id}", "delete"): {
                        "200",
                        "401",
                        "403",
                        "404",
                        "409",
                        "422",
                    },
                    ("/v1/study-planning/todos/{todo_id}/report", "put"): {
                        "200",
                        "400",
                        "401",
                        "403",
                        "404",
                        "409",
                        "422",
                    },
                    (
                        "/v1/study-planning/activity-blocks/{block_id}/report",
                        "put",
                    ): {"200", "400", "401", "403", "404", "409", "422"},
                    (
                        "/v1/study-planning/question-blocks/{block_id}/report",
                        "put",
                    ): {"200", "400", "401", "403", "404", "409", "422"},
                    (
                        "/v1/study-planning/learning-blocks/{block_id}/report",
                        "put",
                    ): {"200", "400", "401", "403", "404", "409", "422"},
                    ("/v1/study/planned-block-progress/query", "post"): {
                        "200",
                        "401",
                        "403",
                        "422",
                    },
                    (
                        "/v1/study/students/{student_id}/planned-block-progress/query",
                        "post",
                    ): {"200", "401", "403", "422"},
                }
                for (path, method), statuses in expected_responses.items():
                    operation = schema["paths"][path][method]
                    assert set(operation["responses"]) == statuses
                    assert all(
                        response["description"]
                        for response in operation["responses"].values()
                    )
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_batch_future_plan_statuses(
    study_planning_containers: ContainerEndpoints,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_maker = _configure(study_planning_containers)

    async def scenario() -> None:
        counselor_id = uuid4()
        other_counselor_id = uuid4()
        complete_student_id = uuid4()
        partial_student_id = uuid4()
        self_only_student_id = uuid4()
        other_author_student_id = uuid4()
        unassigned_student_id = uuid4()
        fixed_now = datetime(2026, 10, 5, 12, tzinfo=UTC)
        today = fixed_now.astimezone(planning_domain.TEHRAN).date()
        future_dates = tuple(today + timedelta(days=offset) for offset in range(1, 5))
        range_start = future_dates[0]
        range_end = future_dates[-1]
        monkeypatch.setattr(planning_queries, "utc_now", lambda: fixed_now)
        monkeypatch.setattr(ENVS.STUDY_PLANNING, "FUTURE_PLAN_DAYS", 4)

        assigned_student_ids = (
            complete_student_id,
            partial_student_id,
            self_only_student_id,
            other_author_student_id,
        )
        async with session_maker.begin() as session:
            relation_values: list[dict[object, object]] = [
                {
                    StudentRelationModel.student_id: relations_domain.StudentId(
                        student_id
                    ),
                    StudentRelationModel.assigned_counselor_id: (
                        relations_domain.CounselorId(counselor_id)
                    ),
                    StudentRelationModel.assigned_at: fixed_now,
                    StudentRelationModel.created_at: fixed_now,
                    StudentRelationModel.updated_at: fixed_now,
                }
                for student_id in assigned_student_ids
            ]
            await session.execute(
                sa.insert(StudentRelationModel).values(relation_values)
            )

            plan_values: list[dict[object, object]] = []
            for plan_date in future_dates:
                plan_values.append(
                    {
                        StudyPlanModel.id: planning_domain.PlanId(uuid4()),
                        StudyPlanModel.student_id: planning_domain.StudentId(
                            complete_student_id
                        ),
                        StudyPlanModel.source: planning_domain.PlanSource.COUNSELOR,
                        StudyPlanModel.creator_id: planning_domain.CreatorId(
                            counselor_id
                        ),
                        StudyPlanModel.plan_date: plan_date,
                        StudyPlanModel.revision: 1,
                        StudyPlanModel.created_at: fixed_now,
                        StudyPlanModel.updated_at: fixed_now,
                    }
                )
                plan_values.extend(
                    [
                        {
                            StudyPlanModel.id: planning_domain.PlanId(uuid4()),
                            StudyPlanModel.student_id: planning_domain.StudentId(
                                self_only_student_id
                            ),
                            StudyPlanModel.source: planning_domain.PlanSource.SELF,
                            StudyPlanModel.creator_id: planning_domain.CreatorId(
                                self_only_student_id
                            ),
                            StudyPlanModel.plan_date: plan_date,
                            StudyPlanModel.revision: 1,
                            StudyPlanModel.created_at: fixed_now,
                            StudyPlanModel.updated_at: fixed_now,
                        },
                        {
                            StudyPlanModel.id: planning_domain.PlanId(uuid4()),
                            StudyPlanModel.student_id: planning_domain.StudentId(
                                other_author_student_id
                            ),
                            StudyPlanModel.source: planning_domain.PlanSource.COUNSELOR,
                            StudyPlanModel.creator_id: planning_domain.CreatorId(
                                other_counselor_id
                            ),
                            StudyPlanModel.plan_date: plan_date,
                            StudyPlanModel.revision: 1,
                            StudyPlanModel.created_at: fixed_now,
                            StudyPlanModel.updated_at: fixed_now,
                        },
                    ]
                )
            for plan_date in (today, *future_dates[:-1]):
                plan_values.append(
                    {
                        StudyPlanModel.id: planning_domain.PlanId(uuid4()),
                        StudyPlanModel.student_id: planning_domain.StudentId(
                            partial_student_id
                        ),
                        StudyPlanModel.source: planning_domain.PlanSource.COUNSELOR,
                        StudyPlanModel.creator_id: planning_domain.CreatorId(
                            counselor_id
                        ),
                        StudyPlanModel.plan_date: plan_date,
                        StudyPlanModel.revision: 1,
                        StudyPlanModel.created_at: fixed_now,
                        StudyPlanModel.updated_at: fixed_now,
                    }
                )
            await session.execute(sa.insert(StudyPlanModel).values(plan_values))

        endpoint = "/v1/study-planning/students/future-plan-status/query"
        counselor_headers = _headers(
            counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            app.dependency_overrides[get_session_maker] = lambda: session_maker
            try:
                payload: dict[str, object] = {
                    "student_ids": [
                        str(partial_student_id),
                        str(complete_student_id),
                        str(self_only_student_id),
                        str(other_author_student_id),
                    ]
                }
                response = await client.post(
                    endpoint, headers=counselor_headers, json=payload
                )
                assert response.status_code == 200, response.text
                assert response.json()["data"]["future_days"] == 4
                assert response.json()["data"]["items"] == [
                    {
                        "student_id": str(partial_student_id),
                        "has_complete_future_plan": False,
                    },
                    {
                        "student_id": str(complete_student_id),
                        "has_complete_future_plan": True,
                    },
                    {
                        "student_id": str(self_only_student_id),
                        "has_complete_future_plan": False,
                    },
                    {
                        "student_id": str(other_author_student_id),
                        "has_complete_future_plan": False,
                    },
                ]

                async with session_maker.begin() as session:
                    await session.execute(sa.text("SET LOCAL enable_seqscan = off"))
                    explain_params: dict[str, Any] = {
                        "creator_id": counselor_id,
                        "student_a": complete_student_id,
                        "student_b": partial_student_id,
                        "range_start": range_start,
                        "range_end": range_end,
                    }
                    explain_rows = (
                        (
                            await session.execute(
                                sa.text(
                                    "EXPLAIN (ANALYZE, BUFFERS) "
                                    "SELECT student_id FROM study_plans "
                                    "WHERE creator_id = :creator_id "
                                    "AND student_id IN (:student_a, :student_b) "
                                    "AND source = 'COUNSELOR' "
                                    "AND plan_date >= :range_start "
                                    "AND plan_date <= :range_end "
                                    "GROUP BY student_id "
                                    "HAVING count(DISTINCT plan_date) = 4"
                                ),
                                explain_params,
                            )
                        )
                        .tuples()
                        .all()
                    )
                    explain_plan = "\n".join(row[0] for row in explain_rows)
                    assert "Index" in explain_plan

                unauthorized_payload: dict[str, object] = {
                    "student_ids": [
                        str(complete_student_id),
                        str(unassigned_student_id),
                    ]
                }
                unauthorized = await client.post(
                    endpoint, headers=counselor_headers, json=unauthorized_payload
                )
                assert unauthorized.status_code == 403

                student_forbidden = await client.post(
                    endpoint,
                    headers=_headers(
                        complete_student_id, identity_domain.PlatformRole.USER
                    ),
                    json={"student_ids": [str(complete_student_id)]},
                )
                assert student_forbidden.status_code == 403

                invalid_payloads: tuple[dict[str, object], ...] = (
                    {"student_ids": []},
                    {
                        "student_ids": [
                            str(complete_student_id),
                            str(complete_student_id),
                        ]
                    },
                    {"student_ids": [str(uuid4()) for _ in range(101)]},
                )
                for invalid_payload in invalid_payloads:
                    invalid = await client.post(
                        endpoint, headers=counselor_headers, json=invalid_payload
                    )
                    assert invalid.status_code == 422

                monkeypatch.setattr(ENVS.STUDY_PLANNING, "FUTURE_PLAN_DAYS", 3)
                configured_range = await client.post(
                    endpoint,
                    headers=counselor_headers,
                    json={"student_ids": [str(partial_student_id)]},
                )
                assert configured_range.status_code == 200, configured_range.text
                assert configured_range.json()["data"]["future_days"] == 3
                assert (
                    configured_range.json()["data"]["items"][0][
                        "has_complete_future_plan"
                    ]
                    is True
                )
            finally:
                app.dependency_overrides.pop(get_session_maker, None)

    asyncio.run(scenario())
