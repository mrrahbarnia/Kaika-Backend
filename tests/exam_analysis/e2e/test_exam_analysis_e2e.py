"""Exam analysis end-to-end tests."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.events import OutboxWriter, event_type_for
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.exam_analysis import domain as exam_domain
from src.modules.exam_analysis.infra.db_models import ExamPeriodWindowModel
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.learning_directory import domain as directory_domain
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import LearningDirectoryRepository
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
    ENVS.JWT.SECRET_KEY = "exam-analysis-e2e-secret-key-at-least-32-bytes"

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.downgrade(config, "8c2f7a1d4b6e")
    command.upgrade(config, "head")
    command.check(config)
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _headers(user_id: UUID, role: identity_domain.PlatformRole) -> dict[str, str]:
    jwt = JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    )
    token = jwt.create_access(
        TokenIdentity(user_id=identity_domain.UserId(user_id), role=role)
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.e2e
def test_exam_analysis_full_lifecycle_and_openapi(
    exam_analysis_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(exam_analysis_containers)

    async def scenario() -> None:
        # Bootstrap directory items so that subject and topic UUIDs exist in catalog
        directory_bootstrap = LearningDirectoryBootstrapService(
            repo=LearningDirectoryRepository(),
            session_maker=session_maker,
            outbox_writer=OutboxWriter(PostgresEventRepo()),
        )
        await directory_bootstrap.seed_required_data()
        await directory_bootstrap.reconcile()

        # Pick real catalog item UUIDs from the manifest
        subject_catalog_id = directory_domain.CATALOG_ITEM_MANIFEST[0].item_id
        topic_catalog_id = directory_domain.CATALOG_ITEM_MANIFEST[2].item_id

        student_a = uuid4()
        student_b = uuid4()
        grade_eleven = next(
            grade for grade in directory_domain.GRADE_MANIFEST if grade.ordinal == 11
        )
        mathematics_track_id = next(
            track.track_id
            for track in directory_domain.ACADEMIC_TRACK_MANIFEST
            if track.code is directory_domain.AcademicTrackCode.MATHEMATICS
        )
        experimental_track_id = next(
            track.track_id
            for track in directory_domain.ACADEMIC_TRACK_MANIFEST
            if track.code
            is directory_domain.AcademicTrackCode.EXPERIMENTAL_SCIENCES
        )
        curriculum_id = next(
            item.curriculum_id
            for item in directory_domain.CURRICULUM_MANIFEST
            if item.grade_id == grade_eleven.grade_id
            and item.track_id == mathematics_track_id
        )
        unrelated_curriculum_id = next(
            item.curriculum_id
            for item in directory_domain.CURRICULUM_MANIFEST
            if item.grade_id == grade_eleven.grade_id
            and item.track_id == experimental_track_id
        )
        now = datetime.now(UTC)
        async with session_maker.begin() as session:
            await session.execute(
                sa.insert(ExamPeriodWindowModel).values(
                    {
                        ExamPeriodWindowModel.id: exam_domain.PeriodWindowId(uuid4()),
                        ExamPeriodWindowModel.start_date: datetime(
                            2026, 1, 1, tzinfo=UTC
                        ).date(),
                        ExamPeriodWindowModel.end_date: datetime(
                            2026, 12, 31, tzinfo=UTC
                        ).date(),
                        ExamPeriodWindowModel.max_exams: 10,
                        ExamPeriodWindowModel.created_at: now,
                        ExamPeriodWindowModel.updated_at: now,
                    }
                )
            )
            for index, student_id in enumerate((student_a, student_b), start=1):
                await session.execute(
                    sa.insert(AccountModel).values(
                        {
                            AccountModel.id: identity_domain.UserId(student_id),
                            AccountModel.hashed_password: "seed-hash",
                            AccountModel.pending_password_hash: None,
                            AccountModel.phone_number: f"+9892000000{index:02d}",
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
                            ProfileModel.user_id: identity_domain.UserId(student_id),
                            ProfileModel.first_name: "Student",
                            ProfileModel.last_name: str(index),
                            ProfileModel.avatar: "avatar",
                            ProfileModel.curriculum_id: identity_domain.CurriculumId(
                                curriculum_id
                                if student_id == student_a
                                else unrelated_curriculum_id
                            ),
                            ProfileModel.invitation_code: f"EXAMSTD{index:05d}",
                            ProfileModel.invited_by_user_id: None,
                        }
                    )
                )
        headers_a = _headers(student_a, identity_domain.PlatformRole.USER)
        headers_b = _headers(student_b, identity_domain.PlatformRole.USER)

        app.dependency_overrides[get_session_maker] = lambda: session_maker

        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # -----------------------------------------------------------
                # 1. Draft Creation Validation
                # -----------------------------------------------------------
                # Unauthorized request
                unauth = await client.post(
                    "/v1/exam-analyses",
                    json={"title": "Math Exam", "exam_date": "2026-09-20"},
                )
                assert unauth.status_code == 401

                # Future exam date -> 400
                future_date = (
                    datetime.now(UTC) + timedelta(days=2)
                ).date().isoformat()
                future_resp = await client.post(
                    "/v1/exam-analyses",
                    json={"title": "Math Exam", "exam_date": future_date},
                    headers=headers_a,
                )
                assert future_resp.status_code == 400

                # Empty title -> 422 (schema validation)
                empty_resp = await client.post(
                    "/v1/exam-analyses",
                    json={"title": "", "exam_date": "2026-09-20"},
                    headers=headers_a,
                )
                assert empty_resp.status_code == 422

                # Whitespace title -> 400 (domain title validation)
                blank_resp = await client.post(
                    "/v1/exam-analyses",
                    json={"title": "   ", "exam_date": "2026-09-20"},
                    headers=headers_a,
                )
                assert blank_resp.status_code == 400

                # Valid creation (Student A)
                create_resp = await client.post(
                    "/v1/exam-analyses",
                    json={
                        "title": "Comprehensive Biology Exam",
                        "exam_date": "2026-09-20",
                    },
                    headers=headers_a,
                )
                assert create_resp.status_code == 201
                exam_data = create_resp.json()["data"]
                exam_id = exam_data["id"]
                assert exam_data["title"] == "Comprehensive Biology Exam"
                assert exam_data["status"] == "draft"
                assert exam_data["version"] == 1
                assert exam_data["completed_at"] is None

                # Test unversioned alias endpoint
                unversioned_create = await client.post(
                    "/exam-analyses",
                    json={
                        "title": "Unversioned Test Exam",
                        "exam_date": "2026-09-20",
                    },
                    headers=headers_a,
                )
                assert unversioned_create.status_code == 404

                # -----------------------------------------------------------
                # 2. Add Subject Result
                # -----------------------------------------------------------
                # Unknown subject id (not in catalog) -> 404
                unknown_sub_id = uuid4()
                unknown_sub_resp = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{unknown_sub_id}",
                    json={
                        "version": 1,
                        "total_questions": 10,
                        "correct": 7,
                        "wrong": 2,
                        "unanswered": 1,
                        "uncertain_correct": 1,
                    },
                    headers=headers_a,
                )
                assert unknown_sub_resp.status_code == 404

                # Invalid counts (correct + wrong + unanswered != total) -> 400
                invalid_counts_resp = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    json={
                        "version": 1,
                        "total_questions": 10,
                        "correct": 6,
                        "wrong": 2,
                        "unanswered": 1,
                        "uncertain_correct": 1,
                    },
                    headers=headers_a,
                )
                assert invalid_counts_resp.status_code == 400

                # Valid subject upsert
                sub_resp = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    json={
                        "version": 1,
                        "total_questions": 10,
                        "correct": 7,
                        "wrong": 2,
                        "unanswered": 1,
                        "uncertain_correct": 1,
                    },
                    headers=headers_a,
                )
                assert sub_resp.status_code == 200
                sub_data = sub_resp.json()["data"]
                assert sub_data["version"] == 2
                assert len(sub_data["subjects"]) == 1
                assert sub_data["subjects"][0]["total_questions"] == 10

                # -----------------------------------------------------------
                # 3. Incremental Question Saving in Draft Mode
                # -----------------------------------------------------------
                # Save partial questions (only 1 out of 2 wrong questions)
                q1_payload: dict[str, Any] = {
                    "version": 2,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "solving_or_calculation_error",
                            "solution_understanding": "self_understood",
                        }
                    ],
                }
                partial_q_resp = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}/questions",
                    json=q1_payload,
                    headers=headers_a,
                )
                assert partial_q_resp.status_code == 200
                partial_data = partial_q_resp.json()["data"]
                assert partial_data["version"] == 3
                assert len(partial_data["subjects"][0]["questions"]) == 1

                # Exceeding limits in draft mode (3 wrong when subject has wrong=2) -> 400
                excess_payload: dict[str, Any] = {
                    "version": 3,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "solving_or_calculation_error",
                            "solution_understanding": "self_understood",
                        },
                        {
                            "question_number": 2,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "not_studied",
                            "solution_understanding": "understood_with_solution",
                        },
                        {
                            "question_number": 3,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "forgotten",
                            "solution_understanding": "still_not_understood",
                        },
                    ],
                }
                excess_resp = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}/questions",
                    json=excess_payload,
                    headers=headers_a,
                )
                assert excess_resp.status_code == 400

                # -----------------------------------------------------------
                # 4. Incomplete Completion Attempt
                # -----------------------------------------------------------
                incomplete_comp = await client.post(
                    f"/v1/exam-analyses/{exam_id}/complete",
                    json={"version": 3},
                    headers=headers_a,
                )
                assert incomplete_comp.status_code == 400
                # Structured error details describe missing counts
                incomplete_body = incomplete_comp.json()
                assert "incomplete" in incomplete_body["message"].lower()

                # -----------------------------------------------------------
                # 5. Provide All Required Questions and Complete
                # -----------------------------------------------------------
                # Required: 2 wrong (q1, q2), 1 unanswered (q3), 1 uncertain_correct (q4)
                full_questions_payload: dict[str, Any] = {
                    "version": 3,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "solving_or_calculation_error",
                            "solution_understanding": "self_understood",
                        },
                        {
                            "question_number": 2,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "not_studied",
                            "solution_understanding": "understood_with_solution",
                        },
                        {
                            "question_number": 3,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "unanswered",
                            "reason": "time_shortage",
                            "solution_understanding": "self_understood",
                        },
                        {
                            "question_number": 4,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "correct_uncertain",
                            "reason": "hesitation_between_options",
                            "solution_understanding": "self_understood",
                        },
                    ],
                }
                save_full_q = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}/questions",
                    json=full_questions_payload,
                    headers=headers_a,
                )
                assert save_full_q.status_code == 200
                assert save_full_q.json()["data"]["version"] == 4

                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(ProfileModel)
                        .where(ProfileModel.user_id == student_a)
                        .values(
                            {
                                ProfileModel.curriculum_id: identity_domain.CurriculumId(
                                    unrelated_curriculum_id
                                )
                            }
                        )
                    )
                changed_curriculum_completion = await client.post(
                    f"/v1/exam-analyses/{exam_id}/complete",
                    json={"version": 4},
                    headers=headers_a,
                )
                assert changed_curriculum_completion.status_code == 404
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(ProfileModel)
                        .where(ProfileModel.user_id == student_a)
                        .values(
                            {
                                ProfileModel.curriculum_id: identity_domain.CurriculumId(
                                    curriculum_id
                                )
                            }
                        )
                    )

                complete_resp = await client.post(
                    f"/v1/exam-analyses/{exam_id}/complete",
                    json={"version": 4},
                    headers=headers_a,
                )
                assert complete_resp.status_code == 200
                completed_data = complete_resp.json()["data"]
                assert completed_data["status"] == "completed"
                assert completed_data["completed_at"] is not None
                assert completed_data["version"] == 5
                assert completed_data["report"] is not None

                # Verify outbox event was persisted in database
                async with session_maker() as session:
                    outbox_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type = :event_type "
                            "AND payload->'data'->>'exam_analysis_id' = :exam_id"
                        ),
                        {
                            "event_type": event_type_for(
                                exam_domain.ExamAnalysisCompleted
                            ),
                            "exam_id": exam_id,
                        },
                    )
                    assert outbox_count == 1

                # -----------------------------------------------------------
                # 6. Read Projection and Detail Views
                # -----------------------------------------------------------
                # Detail view
                detail_resp = await client.get(
                    f"/v1/exam-analyses/{exam_id}",
                    headers=headers_a,
                )
                assert detail_resp.status_code == 200
                detail_data = detail_resp.json()["data"]
                assert detail_data["id"] == exam_id
                assert detail_data["status"] == "completed"
                assert len(detail_data["subjects"]) == 1
                assert len(detail_data["subjects"][0]["questions"]) == 4

                # Report projection
                report_resp = await client.get(
                    f"/v1/exam-analyses/{exam_id}/report",
                    headers=headers_a,
                )
                assert report_resp.status_code == 200
                rep_data = report_resp.json()["data"]
                assert rep_data["exam_analysis_id"] == exam_id
                assert rep_data["report_data"]["summary"]["total_questions"] == 10
                assert rep_data["report_data"]["summary"]["correct"] == 7
                assert rep_data["report_data"]["summary"]["wrong"] == 2
                assert rep_data["report_data"]["summary"]["unanswered"] == 1
                assert rep_data["report_data"]["summary"]["uncertain_correct"] == 1
                assert (
                    rep_data["report_data"]["reason_distribution"][
                        "solving_or_calculation_error"
                    ]
                    == 1
                )
                assert (
                    rep_data["report_data"]["reason_distribution"]["not_studied"]
                    == 1
                )

                # Unversioned read endpoint
                unversioned_get = await client.get(
                    f"/exam-analyses/{exam_id}",
                    headers=headers_a,
                )
                assert unversioned_get.status_code == 404

                # -----------------------------------------------------------
                # 7. Optimistic Concurrency Control (OCC)
                # -----------------------------------------------------------
                # Try update with stale version=4 (current is 5) -> 409 Conflict
                stale_update = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    json={
                        "version": 4,
                        "total_questions": 10,
                        "correct": 7,
                        "wrong": 2,
                        "unanswered": 1,
                        "uncertain_correct": 1,
                    },
                    headers=headers_a,
                )
                assert stale_update.status_code == 409

                # -----------------------------------------------------------
                # 8. Ownership / Authorization Isolation
                # -----------------------------------------------------------
                # Student B cannot view Student A's exam analysis -> 403
                b_get = await client.get(
                    f"/v1/exam-analyses/{exam_id}",
                    headers=headers_b,
                )
                assert b_get.status_code == 403

                # Student B cannot view Student A's report -> 403
                b_rep = await client.get(
                    f"/v1/exam-analyses/{exam_id}/report",
                    headers=headers_b,
                )
                assert b_rep.status_code == 403

                # Student B cannot update Student A's exam -> 403
                b_update = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    json={
                        "version": 5,
                        "total_questions": 10,
                        "correct": 7,
                        "wrong": 2,
                        "unanswered": 1,
                        "uncertain_correct": 1,
                    },
                    headers=headers_b,
                )
                assert b_update.status_code == 403

                b_create = await client.post(
                    "/v1/exam-analyses",
                    json={
                        "title": "Irrelevant curriculum exam",
                        "exam_date": "2026-09-21",
                    },
                    headers=headers_b,
                )
                assert b_create.status_code == 201
                b_exam_id = b_create.json()["data"]["id"]
                irrelevant_subject = await client.put(
                    f"/v1/exam-analyses/{b_exam_id}/subjects/{subject_catalog_id}",
                    json={
                        "version": 1,
                        "total_questions": 1,
                        "correct": 1,
                        "wrong": 0,
                        "unanswered": 0,
                        "uncertain_correct": 0,
                    },
                    headers=headers_b,
                )
                assert irrelevant_subject.status_code == 404

                # -----------------------------------------------------------
                # 9. Post-Completion Immutability
                # -----------------------------------------------------------
                # Re-completing already completed exam -> 409
                re_complete = await client.post(
                    f"/v1/exam-analyses/{exam_id}/complete",
                    json={"version": 5},
                    headers=headers_a,
                )
                assert re_complete.status_code == 409

                # Any completed subject update is rejected -> 409
                invalid_post_comp = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    json={
                        "version": 5,
                        "total_questions": 10,
                        "correct": 6,
                        "wrong": 3,
                        "unanswered": 1,
                        "uncertain_correct": 1,
                    },
                    headers=headers_a,
                )
                assert invalid_post_comp.status_code == 409

                # Completed analyses are immutable, including question corrections.
                corrected_questions_payload: dict[str, Any] = {
                    "version": 5,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "forgotten",  # changed from solving_or_calculation_error
                            "solution_understanding": "self_understood",
                        }
                    ],
                }
                correct_resp = await client.put(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}/questions",
                    json=corrected_questions_payload,
                    headers=headers_a,
                )
                assert correct_resp.status_code == 409

                # -----------------------------------------------------------
                # 10. OpenAPI Schema Verification
                # -----------------------------------------------------------
                openapi = (await client.get("/openapi.json")).json()
                paths = openapi["paths"]
                assert "/v1/exam-analyses" in paths
                assert "/v1/exam-analyses/{exam_analysis_id}" in paths
                assert (
                    "/v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}"
                    in paths
                )
                assert (
                    "/v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}/questions"
                    in paths
                )
                assert "/v1/exam-analyses/{exam_analysis_id}/complete" in paths
                assert "/v1/exam-analyses/{exam_analysis_id}/report" in paths

        finally:
            app.dependency_overrides.pop(get_session_maker, None)

    asyncio.run(scenario())
