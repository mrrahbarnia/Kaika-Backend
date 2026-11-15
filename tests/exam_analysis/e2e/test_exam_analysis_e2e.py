"""Exam analysis end-to-end tests."""

import asyncio
from datetime import UTC, date, datetime, timedelta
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
from src.modules.counselor_relations import domain as relations_domain
from src.modules.counselor_relations.infra.db_models import StudentRelationModel
from src.modules.events import event_type_for
from src.modules.exam_analysis import domain as exam_domain
from src.modules.exam_analysis.infra.db_models import (
    ExamAnalysisModel,
    ExamAnalysisReportModel,
    ExamPeriodWindowModel,
    ExamQuestionAnalysisModel,
    ExamSubjectResultModel,
)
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
from src.shared.entrypoint.dependencies import get_session_maker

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
    ENVS.JWT.SECRET_KEY = "exam-analysis-e2e-secret-key-at-least-32-bytes"

    async def _init_extensions() -> None:
        temp_engine = create_async_engine(ENVS.POSTGRESQL.get_url)
        async with temp_engine.begin() as conn:
            await conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        await temp_engine.dispose()

    asyncio.run(_init_extensions())

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    # command.check(config)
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
        )
        await directory_bootstrap.seed_required_data()

        chapter_catalog_id = directory_domain.CatalogItemId(
            UUID("01a03939-58cc-7000-8000-000000000001")
        )
        section_catalog_id = directory_domain.CatalogItemId(
            UUID("01a03939-58cd-7000-8000-000000000001")
        )
        # Pick real catalog item UUIDs from the manifest (courses for Grade 11 Math)
        subject_catalog_id = DIRECTORY_MANIFESTS.catalog[5].item_id  # ریاضی یازدهم (course)
        second_subject_catalog_id = DIRECTORY_MANIFESTS.catalog[28].item_id  # فیزیک یازدهم (course)
        topic_catalog_id = DIRECTORY_MANIFESTS.catalog[7].item_id  # مفهوم تابع (section)
        second_topic_catalog_id = DIRECTORY_MANIFESTS.catalog[30].item_id  # بار الکتریکی (section)

        course_catalog_id = subject_catalog_id
        catalog_manifest: tuple[directory_domain.CatalogManifestItem, ...] = (
            *DIRECTORY_MANIFESTS.catalog,
            directory_domain.CatalogManifestItem(
                item_id=chapter_catalog_id,
                parent_id=course_catalog_id,
                name="حد و پیوستگی",
                item_type=directory_domain.CatalogItemType.CHAPTER,
            ),
            directory_domain.CatalogManifestItem(
                item_id=section_catalog_id,
                parent_id=chapter_catalog_id,
                name="تعریف حد",
                item_type=directory_domain.CatalogItemType.SECTION,
            ),
        )
        await directory_bootstrap.reconcile(
            catalog_manifest=catalog_manifest,
            instructor_manifest=DIRECTORY_MANIFESTS.instructors,
            resource_manifest=DIRECTORY_MANIFESTS.resources,
            academic_manifest=DIRECTORY_MANIFESTS.academic,
        )

        student_a = uuid4()
        student_b = uuid4()
        counselor_id = uuid4()
        unassigned_counselor_id = uuid4()
        admin_id = uuid4()
        grade_eleven = next(
            grade
            for grade in DIRECTORY_MANIFESTS.academic.grades
            if grade.ordinal == 11
        )
        mathematics_track_id = next(
            track.track_id
            for track in DIRECTORY_MANIFESTS.academic.tracks
            if track.code is directory_domain.AcademicTrackCode.MATHEMATICS
        )
        humanities_track_id = next(
            track.track_id
            for track in DIRECTORY_MANIFESTS.academic.tracks
            if track.code is directory_domain.AcademicTrackCode.HUMANITIES
        )
        curriculum_id = next(
            item.curriculum_id
            for item in DIRECTORY_MANIFESTS.academic.curricula
            if item.grade_id == grade_eleven.grade_id
            and item.track_id == mathematics_track_id
        )
        unrelated_curriculum_id = next(
            item.curriculum_id
            for item in DIRECTORY_MANIFESTS.academic.curricula
            if item.grade_id == grade_eleven.grade_id
            and item.track_id == humanities_track_id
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
            await session.execute(
                sa.insert(StudentRelationModel).values(
                    {
                        StudentRelationModel.student_id: relations_domain.StudentId(
                            student_a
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
        headers_a = _headers(student_a, identity_domain.PlatformRole.USER)
        headers_b = _headers(student_b, identity_domain.PlatformRole.USER)
        counselor_headers = _headers(
            counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        unassigned_counselor_headers = _headers(
            unassigned_counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        admin_headers = _headers(admin_id, identity_domain.PlatformRole.ADMIN)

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

                missing_analysis_id = uuid4()
                missing_analysis_report = await client.get(
                    f"/v1/exam-analyses/{missing_analysis_id}/report",
                    headers=headers_a,
                )
                assert missing_analysis_report.status_code == 404
                assert (
                    missing_analysis_report.json()["message"]
                    == f"exam analysis {missing_analysis_id} not found"
                )

                draft_report = await client.get(
                    f"/v1/exam-analyses/{exam_id}/report",
                    headers=headers_a,
                )
                assert draft_report.status_code == 404
                assert (
                    draft_report.json()["message"]
                    == f"completed report for exam analysis {exam_id} not found"
                )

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
                subject_result_id = UUID(sub_data["subjects"][0]["id"])

                # -----------------------------------------------------------
                # 3. Incremental Question Saving in Draft Mode
                # -----------------------------------------------------------
                for rejected_topic_id in (
                    chapter_catalog_id,
                    subject_catalog_id,
                ):
                    rejected_topic_payload: dict[str, Any] = {
                        "version": 2,
                        "questions": [
                            {
                                "question_number": 1,
                                "topic_id": str(rejected_topic_id),
                                "response_status": "wrong",
                                "reason": "solving_or_calculation_error",
                                "solution_understanding": "self_understood",
                            }
                        ],
                    }
                    rejected_topic_resp = await client.put(
                        f"/v1/exam-analyses/{exam_id}/subjects/"
                        f"{subject_catalog_id}/questions",
                        json=rejected_topic_payload,
                        headers=headers_a,
                    )
                    assert rejected_topic_resp.status_code == 404

                # A section is accepted while saving a partial question set.
                q1_payload: dict[str, Any] = {
                    "version": 2,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(section_catalog_id),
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
                            "reason": "poor_time_management",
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

                draft_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    headers=headers_a,
                )
                assert draft_subject_detail.status_code == 200
                assert [
                    question["question_number"]
                    for question in draft_subject_detail.json()["data"]["questions"]
                ] == [1, 2, 3, 4]
                counselor_draft_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    headers=counselor_headers,
                )
                assert counselor_draft_subject_detail.status_code == 403
                other_student_draft_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    headers=headers_b,
                )
                assert other_student_draft_subject_detail.status_code == 403

                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(ExamQuestionAnalysisModel)
                        .where(
                            ExamQuestionAnalysisModel.exam_subject_result_id
                            == exam_domain.SubjectResultId(subject_result_id),
                            ExamQuestionAnalysisModel.question_number == 1,
                        )
                        .values(
                            {
                                ExamQuestionAnalysisModel.topic_id: (
                                    exam_domain.TopicId(chapter_catalog_id)
                                )
                            }
                        )
                    )
                invalid_topic_completion = await client.post(
                    f"/v1/exam-analyses/{exam_id}/complete",
                    json={"version": 4},
                    headers=headers_a,
                )
                assert invalid_topic_completion.status_code == 404
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(ExamQuestionAnalysisModel)
                        .where(
                            ExamQuestionAnalysisModel.exam_subject_result_id
                            == exam_domain.SubjectResultId(subject_result_id),
                            ExamQuestionAnalysisModel.question_number == 1,
                        )
                        .values(
                            {
                                ExamQuestionAnalysisModel.topic_id: (
                                    exam_domain.TopicId(topic_catalog_id)
                                )
                            }
                        )
                    )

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
                assert "report" not in completed_data

                # Verify outbox event was persisted in database
                async with session_maker() as session:
                    outbox_params: dict[str, str] = {
                        "event_type": event_type_for(exam_domain.ExamAnalysisCompleted),
                        "exam_id": exam_id,
                    }
                    outbox_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type = :event_type "
                            "AND payload->'data'->>'exam_analysis_id' = :exam_id"
                        ),
                        outbox_params,
                    )
                    assert outbox_count == 1
                    outbox_total_params: dict[str, str] = {"exam_id": exam_id}
                    outbox_total = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE payload->'data'->>'exam_analysis_id' = :exam_id"
                        ),
                        outbox_total_params,
                    )
                    assert outbox_total == 1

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
                assert "report" not in detail_data

                subject_detail_resp = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    headers=headers_a,
                )
                assert subject_detail_resp.status_code == 200
                subject_detail: dict[str, Any] = subject_detail_resp.json()["data"]
                assert set(subject_detail) == {
                    "total_questions",
                    "correct",
                    "wrong",
                    "unanswered",
                    "uncertain_correct",
                    "created_at",
                    "questions",
                }
                assert subject_detail["total_questions"] == 10
                assert subject_detail["correct"] == 7
                assert subject_detail["wrong"] == 2
                assert subject_detail["unanswered"] == 1
                assert subject_detail["uncertain_correct"] == 1
                assert [
                    question["question_number"]
                    for question in subject_detail["questions"]
                ] == [1, 2, 3, 4]
                assert all(
                    set(question)
                    == {
                        "id",
                        "question_number",
                        "topic_id",
                        "response_status",
                        "reason",
                        "solution_understanding",
                        "created_at",
                    }
                    for question in subject_detail["questions"]
                )

                missing_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{uuid4()}",
                    headers=headers_a,
                )
                assert missing_subject_detail.status_code == 404
                missing_exam_subject_detail = await client.get(
                    f"/v1/exam-analyses/{uuid4()}/subjects/{subject_catalog_id}",
                    headers=headers_a,
                )
                assert missing_exam_subject_detail.status_code == 404
                malformed_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/not-a-uuid",
                    headers=headers_a,
                )
                assert malformed_subject_detail.status_code == 422

                for lifecycle_status in (
                    exam_domain.ExamAnalysisStatus.PROCESSING,
                    exam_domain.ExamAnalysisStatus.FAILED,
                ):
                    async with session_maker.begin() as session:
                        await session.execute(
                            sa.update(ExamAnalysisModel)
                            .where(
                                ExamAnalysisModel.id
                                == exam_domain.ExamAnalysisId(UUID(exam_id))
                            )
                            .values(
                                {
                                    ExamAnalysisModel.status: lifecycle_status,
                                    ExamAnalysisModel.completed_at: None,
                                }
                            )
                        )
                    owner_lifecycle_exam = await client.get(
                        f"/v1/exam-analyses/{exam_id}",
                        headers=headers_a,
                    )
                    assert owner_lifecycle_exam.status_code == 200
                    assert (
                        owner_lifecycle_exam.json()["data"]["status"] == "processing"
                    )
                    owner_lifecycle_list = await client.get(
                        "/v1/exam-analyses",
                        headers=headers_a,
                    )
                    assert owner_lifecycle_list.status_code == 200
                    assert owner_lifecycle_list.json()["data"]["items"] == [
                        {
                            "id": exam_id,
                            "title": "Comprehensive Biology Exam",
                            "status": "processing",
                            "exam_date": "2026-09-20",
                        }
                    ]
                    processing_list = await client.get(
                        "/v1/exam-analyses",
                        params={"status": "processing"},
                        headers=headers_a,
                    )
                    assert processing_list.status_code == 200
                    assert [
                        item["id"]
                        for item in processing_list.json()["data"]["items"]
                    ] == [exam_id]
                    if lifecycle_status is exam_domain.ExamAnalysisStatus.FAILED:
                        failed_filter = await client.get(
                            "/v1/exam-analyses",
                            params={"status": "failed"},
                            headers=headers_a,
                        )
                        assert failed_filter.status_code == 422
                    owner_lifecycle_detail = await client.get(
                        f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                        headers=headers_a,
                    )
                    assert owner_lifecycle_detail.status_code == 200
                    counselor_lifecycle_detail = await client.get(
                        f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                        headers=counselor_headers,
                    )
                    assert counselor_lifecycle_detail.status_code == 403

                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(ExamAnalysisModel)
                        .where(
                            ExamAnalysisModel.id
                            == exam_domain.ExamAnalysisId(UUID(exam_id))
                        )
                        .values(
                            {
                                ExamAnalysisModel.status: (
                                    exam_domain.ExamAnalysisStatus.COMPLETED
                                ),
                                ExamAnalysisModel.completed_at: datetime.fromisoformat(
                                    completed_data["completed_at"]
                                ),
                            }
                        )
                    )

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
                subject_report: dict[str, Any] = rep_data["report_data"]["subjects"][0]
                assert subject_report["percentage"] == 63.33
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
                assert (
                    subject_report["reason_distribution"][
                        "solving_or_calculation_error"
                    ]
                    == 1
                )
                assert subject_report["reason_distribution"]["not_studied"] == 1
                assert (
                    rep_data["report_data"]["topic_distribution"][str(topic_catalog_id)]
                    == 4
                )
                assert subject_report["topic_distribution"][str(topic_catalog_id)] == 4
                async with session_maker() as session:
                    student_read_at = await session.scalar(
                        sa.select(ExamAnalysisModel.counselor_read_at).where(
                            ExamAnalysisModel.id
                            == exam_domain.ExamAnalysisId(UUID(exam_id))
                        )
                    )
                    assert student_read_at is None

                # -----------------------------------------------------------
                # 7. Paginated Exam Analysis Lists
                # -----------------------------------------------------------
                second_create = await client.post(
                    "/v1/exam-analyses",
                    json={
                        "title": "Earlier Draft Exam",
                        "exam_date": "2026-09-19",
                    },
                    headers=headers_a,
                )
                assert second_create.status_code == 201
                second_exam_id = second_create.json()["data"]["id"]

                unauthenticated_list = await client.get("/v1/exam-analyses")
                assert unauthenticated_list.status_code == 401

                first_page = await client.get(
                    "/v1/exam-analyses",
                    params=[
                        ("limit", "1"),
                        ("period", "2026-09-20,2026-09-20"),
                        ("period", "2026-09-19,2026-09-19"),
                    ],
                    headers=headers_a,
                )
                assert first_page.status_code == 200
                first_page_data = first_page.json()["data"]
                first_page_items: list[dict[str, Any]] = first_page_data["items"]
                assert first_page_items == [
                    {
                        "id": exam_id,
                        "title": "Comprehensive Biology Exam",
                        "status": "completed",
                        "exam_date": "2026-09-20",
                    }
                ]
                assert first_page_data["next_cursor"] is not None

                second_page = await client.get(
                    "/v1/exam-analyses",
                    params={
                        "limit": 1,
                        "cursor": first_page_data["next_cursor"],
                        "period": [
                            "2026-09-20,2026-09-20",
                            "2026-09-19,2026-09-19",
                        ],
                    },
                    headers=headers_a,
                )
                assert second_page.status_code == 200
                second_page_data = second_page.json()["data"]
                assert second_page_data["items"] == [
                    {
                        "id": second_exam_id,
                        "title": "Earlier Draft Exam",
                        "status": "draft",
                        "exam_date": "2026-09-19",
                    }
                ]
                assert second_page_data["next_cursor"] is None

                completed_list = await client.get(
                    "/v1/exam-analyses",
                    params={
                        "status": "completed",
                        "period": [
                            "2026-09-20,2026-09-20",
                            "2026-09-19,2026-09-19",
                        ],
                    },
                    headers=headers_a,
                )
                assert completed_list.status_code == 200
                assert [
                    item["id"] for item in completed_list.json()["data"]["items"]
                ] == [exam_id]

                disjoint_period_list = await client.get(
                    "/v1/exam-analyses",
                    params={
                        "period": [
                            "2026-09-20,2026-09-20",
                            "2026-09-18,2026-09-18",
                        ],
                    },
                    headers=headers_a,
                )
                assert disjoint_period_list.status_code == 200
                assert [
                    item["id"]
                    for item in disjoint_period_list.json()["data"]["items"]
                ] == [exam_id]

                overlapping_period_list = await client.get(
                    "/v1/exam-analyses",
                    params={
                        "period": [
                            "2026-09-19,2026-09-20",
                            "2026-09-20,2026-09-20",
                            "2026-09-19,2026-09-20",
                        ],
                    },
                    headers=headers_a,
                )
                assert overlapping_period_list.status_code == 200
                assert [
                    item["id"]
                    for item in overlapping_period_list.json()["data"]["items"]
                ] == [exam_id, second_exam_id]

                deletion_subject = await client.put(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    json={
                        "version": 1,
                        "total_questions": 1,
                        "correct": 0,
                        "wrong": 1,
                        "unanswered": 0,
                        "uncertain_correct": 0,
                    },
                    headers=headers_a,
                )
                assert deletion_subject.status_code == 200
                deleted_subject_result_id = exam_domain.SubjectResultId(
                    UUID(deletion_subject.json()["data"]["subjects"][0]["id"])
                )
                deletion_question_payload: dict[str, Any] = {
                    "version": 2,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "not_studied",
                            "solution_understanding": "self_understood",
                        }
                    ],
                }
                deletion_question = await client.put(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}/questions",
                    json=deletion_question_payload,
                    headers=headers_a,
                )
                assert deletion_question.status_code == 200

                missing_delete_version = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    headers=headers_a,
                )
                assert missing_delete_version.status_code == 422
                invalid_delete_version = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    params={"version": 0},
                    headers=headers_a,
                )
                assert invalid_delete_version.status_code == 422
                other_student_delete = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    params={"version": 3},
                    headers=headers_b,
                )
                assert other_student_delete.status_code == 403
                counselor_delete = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    params={"version": 3},
                    headers=counselor_headers,
                )
                assert counselor_delete.status_code == 403
                stale_subject_delete = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    params={"version": 2},
                    headers=headers_a,
                )
                assert stale_subject_delete.status_code == 409
                missing_subject_delete = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{uuid4()}",
                    params={"version": 3},
                    headers=headers_a,
                )
                assert missing_subject_delete.status_code == 404
                missing_exam_subject_delete = await client.delete(
                    f"/v1/exam-analyses/{uuid4()}/subjects/{subject_catalog_id}",
                    params={"version": 1},
                    headers=headers_a,
                )
                assert missing_exam_subject_delete.status_code == 404

                delete_subject = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    params={"version": 3},
                    headers=headers_a,
                )
                assert delete_subject.status_code == 200
                assert delete_subject.json() == {
                    "success": True,
                    "message": "Subject result deleted.",
                    "data": None,
                }
                async with session_maker() as session:
                    persisted_version = await session.scalar(
                        sa.select(ExamAnalysisModel.version).where(
                            ExamAnalysisModel.id
                            == exam_domain.ExamAnalysisId(UUID(second_exam_id))
                        )
                    )
                    remaining_subjects = await session.scalar(
                        sa.select(sa.func.count())
                        .select_from(ExamSubjectResultModel)
                        .where(
                            ExamSubjectResultModel.exam_analysis_id
                            == exam_domain.ExamAnalysisId(UUID(second_exam_id))
                        )
                    )
                    remaining_questions = await session.scalar(
                        sa.select(sa.func.count())
                        .select_from(ExamQuestionAnalysisModel)
                        .where(
                            ExamQuestionAnalysisModel.exam_subject_result_id
                            == deleted_subject_result_id
                        )
                    )
                    assert persisted_version == 4
                    assert remaining_subjects == 0
                    assert remaining_questions == 0

                repeated_subject_delete = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    params={"version": 4},
                    headers=headers_a,
                )
                assert repeated_subject_delete.status_code == 404

                restored_subject = await client.put(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}",
                    json={
                        "version": 4,
                        "total_questions": 1,
                        "correct": 0,
                        "wrong": 1,
                        "unanswered": 0,
                        "uncertain_correct": 0,
                    },
                    headers=headers_a,
                )
                assert restored_subject.status_code == 200
                restored_subject_result_id = exam_domain.SubjectResultId(
                    UUID(restored_subject.json()["data"]["subjects"][0]["id"])
                )
                restored_question_payload: dict[str, Any] = {
                    "version": 5,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "not_studied",
                            "solution_understanding": "self_understood",
                        }
                    ],
                }
                restored_question = await client.put(
                    f"/v1/exam-analyses/{second_exam_id}/subjects/{subject_catalog_id}/questions",
                    json=restored_question_payload,
                    headers=headers_a,
                )
                assert restored_question.status_code == 200

                delete_draft = await client.delete(
                    f"/v1/exam-analyses/{second_exam_id}",
                    headers=headers_a,
                )
                assert delete_draft.status_code == 200
                async with session_maker() as session:
                    deleted_analysis_id = exam_domain.ExamAnalysisId(
                        UUID(second_exam_id)
                    )
                    remaining_subjects = await session.scalar(
                        sa.select(sa.func.count())
                        .select_from(ExamSubjectResultModel)
                        .where(
                            ExamSubjectResultModel.exam_analysis_id
                            == deleted_analysis_id
                        )
                    )
                    remaining_questions = await session.scalar(
                        sa.select(sa.func.count())
                        .select_from(ExamQuestionAnalysisModel)
                        .where(
                            ExamQuestionAnalysisModel.exam_subject_result_id
                            == restored_subject_result_id
                        )
                    )
                    assert remaining_subjects == 0
                    assert remaining_questions == 0

                response_exam = await client.post(
                    "/v1/exam-analyses",
                    json={
                        "title": "Complete Subject Response",
                        "exam_date": "2026-09-18",
                    },
                    headers=headers_a,
                )
                assert response_exam.status_code == 201
                response_exam_id = response_exam.json()["data"]["id"]

                first_response_subject = await client.put(
                    f"/v1/exam-analyses/{response_exam_id}/subjects/"
                    f"{subject_catalog_id}",
                    json={
                        "version": 1,
                        "total_questions": 1,
                        "correct": 0,
                        "wrong": 1,
                        "unanswered": 0,
                        "uncertain_correct": 0,
                    },
                    headers=headers_a,
                )
                assert first_response_subject.status_code == 200

                response_question_payload: dict[str, Any] = {
                    "version": 2,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(topic_catalog_id),
                            "response_status": "wrong",
                            "reason": "not_studied",
                            "solution_understanding": "self_understood",
                        }
                    ],
                }
                response_question = await client.put(
                    f"/v1/exam-analyses/{response_exam_id}/subjects/"
                    f"{subject_catalog_id}/questions",
                    json=response_question_payload,
                    headers=headers_a,
                )
                assert response_question.status_code == 200

                second_response_subject = await client.put(
                    f"/v1/exam-analyses/{response_exam_id}/subjects/"
                    f"{second_subject_catalog_id}",
                    json={
                        "version": 3,
                        "total_questions": 1,
                        "correct": 0,
                        "wrong": 0,
                        "unanswered": 1,
                        "uncertain_correct": 0,
                    },
                    headers=headers_a,
                )
                assert second_response_subject.status_code == 200
                complete_subject_data = second_response_subject.json()["data"]
                assert complete_subject_data["version"] == 4
                returned_subjects: list[dict[str, Any]] = complete_subject_data[
                    "subjects"
                ]
                assert [
                    subject["subject_id"] for subject in returned_subjects
                ] == sorted((str(subject_catalog_id), str(second_subject_catalog_id)))
                returned_by_subject: dict[str, dict[str, Any]] = {
                    subject["subject_id"]: subject for subject in returned_subjects
                }
                assert [
                    question["question_number"]
                    for question in returned_by_subject[str(subject_catalog_id)][
                        "questions"
                    ]
                ] == [1]
                assert (
                    returned_by_subject[str(second_subject_catalog_id)]["questions"]
                    == []
                )

                second_response_question_payload: dict[str, Any] = {
                    "version": 4,
                    "questions": [
                        {
                            "question_number": 1,
                            "topic_id": str(second_topic_catalog_id),
                            "response_status": "unanswered",
                            "reason": "poor_time_management",
                            "solution_understanding": "self_understood",
                        }
                    ],
                }
                second_response_question = await client.put(
                    f"/v1/exam-analyses/{response_exam_id}/subjects/"
                    f"{second_subject_catalog_id}/questions",
                    json=second_response_question_payload,
                    headers=headers_a,
                )
                assert second_response_question.status_code == 200
                complete_question_data = second_response_question.json()["data"]
                assert complete_question_data["version"] == 5
                question_response_subjects: list[dict[str, Any]] = (
                    complete_question_data["subjects"]
                )
                assert [
                    subject["subject_id"] for subject in question_response_subjects
                ] == sorted((str(subject_catalog_id), str(second_subject_catalog_id)))
                question_response_by_subject: dict[str, dict[str, Any]] = {
                    subject["subject_id"]: subject
                    for subject in question_response_subjects
                }
                assert [
                    question["question_number"]
                    for question in question_response_by_subject[
                        str(subject_catalog_id)
                    ]["questions"]
                ] == [1]
                assert [
                    question["question_number"]
                    for question in question_response_by_subject[
                        str(second_subject_catalog_id)
                    ]["questions"]
                ] == [1]

                delete_response_exam = await client.delete(
                    f"/v1/exam-analyses/{response_exam_id}",
                    headers=headers_a,
                )
                assert delete_response_exam.status_code == 200

                empty_list = await client.get(
                    "/v1/exam-analyses",
                    headers=headers_b,
                )
                assert empty_list.status_code == 200
                assert empty_list.json()["data"] == {
                    "items": [],
                    "next_cursor": None,
                }

                invalid_cursor = await client.get(
                    "/v1/exam-analyses",
                    params={"cursor": "not-a-cursor"},
                    headers=headers_a,
                )
                assert invalid_cursor.status_code == 400
                reversed_range = await client.get(
                    "/v1/exam-analyses",
                    params={"period": "2026-09-21,2026-09-20"},
                    headers=headers_a,
                )
                assert reversed_range.status_code == 400
                malformed_period = await client.get(
                    "/v1/exam-analyses",
                    params={"period": "2026-09-20"},
                    headers=headers_a,
                )
                assert malformed_period.status_code == 422
                invalid_period_date = await client.get(
                    "/v1/exam-analyses",
                    params={"period": "2026-09-31,2026-10-01"},
                    headers=headers_a,
                )
                assert invalid_period_date.status_code == 422
                too_many_periods = await client.get(
                    "/v1/exam-analyses",
                    params={
                        "period": ["2026-09-20,2026-09-20"] * 13,
                    },
                    headers=headers_a,
                )
                assert too_many_periods.status_code == 422
                legacy_date_filter = await client.get(
                    "/v1/exam-analyses",
                    params={"exam_date_from": "2026-09-20"},
                    headers=headers_a,
                )
                assert legacy_date_filter.status_code == 422
                invalid_status = await client.get(
                    "/v1/exam-analyses",
                    params={"status": "unknown"},
                    headers=headers_a,
                )
                assert invalid_status.status_code == 422

                async with session_maker.begin() as session:
                    await session.execute(sa.text("SET LOCAL enable_seqscan = off"))
                    explain_params: dict[str, Any] = {"student_id": student_a}
                    explain_rows = (
                        (
                            await session.execute(
                                sa.text(
                                    "EXPLAIN SELECT id, title, status, exam_date "
                                    "FROM exam_analyses "
                                    "WHERE student_id = :student_id "
                                    "ORDER BY exam_date DESC, id DESC LIMIT 20"
                                ),
                                explain_params,
                            )
                        )
                        .tuples()
                        .all()
                    )
                    explain_plan = "\n".join(row[0] for row in explain_rows)
                    assert "ix_exam_analyses_student_exam_date_page" in explain_plan

                counselor_list = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    headers=counselor_headers,
                )
                assert counselor_list.status_code == 200
                counselor_items: list[dict[str, Any]] = counselor_list.json()["data"][
                    "items"
                ]
                assert [item["id"] for item in counselor_items] == [exam_id]
                assert all(item["status"] == "completed" for item in counselor_items)
                assert all(
                    set(item)
                    == {"id", "title", "status", "exam_date", "read_status"}
                    for item in counselor_items
                )
                assert counselor_items[0]["read_status"] == "unread"

                counselor_unread_params: dict[str, str] = {
                    "read_filter": "unread"
                }
                counselor_unread_filter = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params=counselor_unread_params,
                    headers=counselor_headers,
                )
                assert counselor_unread_filter.status_code == 200
                assert [
                    item["id"]
                    for item in counselor_unread_filter.json()["data"]["items"]
                ] == [exam_id]

                counselor_read_params: dict[str, str] = {"read_filter": "read"}
                counselor_read_filter = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params=counselor_read_params,
                    headers=counselor_headers,
                )
                assert counselor_read_filter.status_code == 200
                assert counselor_read_filter.json()["data"]["items"] == []

                counselor_unassigned_params: dict[str, str] = {
                    "read_filter": "unassigned"
                }
                counselor_unassigned_filter = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params=counselor_unassigned_params,
                    headers=counselor_headers,
                )
                assert counselor_unassigned_filter.status_code == 200
                assert counselor_unassigned_filter.json()["data"]["items"] == []

                counselor_all_params: dict[str, str] = {"read_filter": "all"}
                counselor_all_filter = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params=counselor_all_params,
                    headers=counselor_headers,
                )
                assert counselor_all_filter.status_code == 200
                assert [
                    item["id"]
                    for item in counselor_all_filter.json()["data"]["items"]
                ] == [exam_id]

                # Test pre-assignment completed exam lifecycle
                pre_assignment_exam_id = str(uuid4())
                pre_exam_date = (now - timedelta(days=2)).date()
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.insert(ExamAnalysisModel).values(
                            {
                                ExamAnalysisModel.id: exam_domain.ExamAnalysisId(
                                    UUID(pre_assignment_exam_id)
                                ),
                                ExamAnalysisModel.student_id: exam_domain.UserId(
                                    student_a
                                ),
                                ExamAnalysisModel.title: "Pre-assignment exam",
                                ExamAnalysisModel.exam_date: pre_exam_date,
                                ExamAnalysisModel.status: (
                                    exam_domain.ExamAnalysisStatus.COMPLETED
                                ),
                                ExamAnalysisModel.version: 1,
                                ExamAnalysisModel.completed_at: now - timedelta(days=2),
                                ExamAnalysisModel.counselor_read_at: None,
                                ExamAnalysisModel.created_at: now - timedelta(days=2),
                                ExamAnalysisModel.updated_at: now - timedelta(days=2),
                            }
                        )
                    )
                    existing_report_data = (
                        await session.scalar(
                            sa.select(ExamAnalysisReportModel.report_data).where(
                                ExamAnalysisReportModel.exam_analysis_id
                                == exam_domain.ExamAnalysisId(UUID(exam_id))
                            )
                        )
                    ) or {}
                    await session.execute(
                        sa.insert(ExamAnalysisReportModel).values(
                            {
                                ExamAnalysisReportModel.exam_analysis_id: (
                                    exam_domain.ExamAnalysisId(
                                        UUID(pre_assignment_exam_id)
                                    )
                                ),
                                ExamAnalysisReportModel.student_id: (
                                    exam_domain.UserId(student_a)
                                ),
                                ExamAnalysisReportModel.exam_date: pre_exam_date,
                                ExamAnalysisReportModel.report_data: existing_report_data,
                                ExamAnalysisReportModel.created_at: now - timedelta(days=2),
                                ExamAnalysisReportModel.updated_at: now - timedelta(days=2),
                            }
                        )
                    )

                # Without filter: returns both exams with appropriate read_status
                both_list = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    headers=counselor_headers,
                )
                assert both_list.status_code == 200
                both_items: list[dict[str, Any]] = both_list.json()["data"]["items"]
                assert len(both_items) == 2
                items_by_id = {item["id"]: item for item in both_items}
                assert items_by_id[exam_id]["read_status"] == "unread"
                assert items_by_id[pre_assignment_exam_id]["read_status"] == "unassigned"

                # Filter unassigned: returns only pre_assignment_exam_id
                unassigned_only = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params={"read_filter": "unassigned"},
                    headers=counselor_headers,
                )
                assert unassigned_only.status_code == 200
                assert [
                    item["id"] for item in unassigned_only.json()["data"]["items"]
                ] == [pre_assignment_exam_id]
                assert unassigned_only.json()["data"]["items"][0]["read_status"] == "unassigned"

                # Filter unread: returns only post-assignment exam_id
                unread_only = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params={"read_filter": "unread"},
                    headers=counselor_headers,
                )
                assert unread_only.status_code == 200
                assert [
                    item["id"] for item in unread_only.json()["data"]["items"]
                ] == [exam_id]

                # Counselor reads pre-assignment exam report -> transitions to read
                pre_exam_report = await client.get(
                    f"/v1/exam-analyses/{pre_assignment_exam_id}/report",
                    headers=counselor_headers,
                )
                assert pre_exam_report.status_code == 200

                # After read: unassigned filter now returns empty, read filter returns it
                after_read_unassigned = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params={"read_filter": "unassigned"},
                    headers=counselor_headers,
                )
                assert after_read_unassigned.status_code == 200
                assert after_read_unassigned.json()["data"]["items"] == []

                after_read_list = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params={"read_filter": "read"},
                    headers=counselor_headers,
                )
                assert after_read_list.status_code == 200
                assert [
                    item["id"] for item in after_read_list.json()["data"]["items"]
                ] == [pre_assignment_exam_id]
                assert after_read_list.json()["data"]["items"][0]["read_status"] == "read"

                # Clean up pre-assignment exam so subsequent test assertions remain untouched
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.delete(ExamAnalysisModel).where(
                            ExamAnalysisModel.id
                            == exam_domain.ExamAnalysisId(UUID(pre_assignment_exam_id))
                        )
                    )

                counselor_invalid_params: dict[str, str] = {
                    "read_filter": "invalid"
                }
                counselor_invalid_filter = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params=counselor_invalid_params,
                    headers=counselor_headers,
                )
                assert counselor_invalid_filter.status_code == 422

                counselor_period_filter = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params={
                        "period": [
                            "2026-09-20,2026-09-20",
                            "2026-09-18,2026-09-18",
                        ],
                    },
                    headers=counselor_headers,
                )
                assert counselor_period_filter.status_code == 200
                assert [
                    item["id"]
                    for item in counselor_period_filter.json()["data"]["items"]
                ] == [exam_id]

                counselor_excluded_period = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params={"period": "2026-09-19,2026-09-19"},
                    headers=counselor_headers,
                )
                assert counselor_excluded_period.status_code == 200
                assert counselor_excluded_period.json()["data"]["items"] == []

                counselor_legacy_date_filter = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params={"exam_date_to": "2026-09-20"},
                    headers=counselor_headers,
                )
                assert counselor_legacy_date_filter.status_code == 422

                unassigned_counselor_list = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    headers=unassigned_counselor_headers,
                )
                assert unassigned_counselor_list.status_code == 403
                student_list_for_student = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    headers=headers_a,
                )
                assert student_list_for_student.status_code == 403

                unassigned_counselor_report = await client.get(
                    f"/v1/exam-analyses/{exam_id}/report",
                    headers=unassigned_counselor_headers,
                )
                assert unassigned_counselor_report.status_code == 403

                unassigned_admin_report = await client.get(
                    f"/v1/exam-analyses/{exam_id}/report",
                    headers=admin_headers,
                )
                assert unassigned_admin_report.status_code == 403

                counselor_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    headers=counselor_headers,
                )
                assert counselor_subject_detail.status_code == 200
                unassigned_counselor_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    headers=unassigned_counselor_headers,
                )
                assert unassigned_counselor_subject_detail.status_code == 403
                unassigned_admin_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    headers=admin_headers,
                )
                assert unassigned_admin_subject_detail.status_code == 403

                async with session_maker() as session:
                    denied_read_at = await session.scalar(
                        sa.select(ExamAnalysisModel.counselor_read_at).where(
                            ExamAnalysisModel.id
                            == exam_domain.ExamAnalysisId(UUID(exam_id))
                        )
                    )
                    assert denied_read_at is None
                    unread_event_params: dict[str, str] = {
                        "event_type": event_type_for(
                            exam_domain.ExamAnalysisReadByCounselor
                        ),
                        "exam_id": exam_id,
                    }
                    unread_event_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type = :event_type "
                            "AND payload->'data'->>'exam_analysis_id' = :exam_id"
                        ),
                        unread_event_params,
                    )
                    assert unread_event_count == 0

                first_counselor_report, concurrent_counselor_report = (
                    await asyncio.gather(
                        client.get(
                            f"/v1/exam-analyses/{exam_id}/report",
                            headers=counselor_headers,
                        ),
                        client.get(
                            f"/v1/exam-analyses/{exam_id}/report",
                            headers=counselor_headers,
                        ),
                    )
                )
                assert first_counselor_report.status_code == 200
                assert concurrent_counselor_report.status_code == 200

                async with session_maker() as session:
                    first_read_at = await session.scalar(
                        sa.select(ExamAnalysisModel.counselor_read_at).where(
                            ExamAnalysisModel.id
                            == exam_domain.ExamAnalysisId(UUID(exam_id))
                        )
                    )
                    assert first_read_at is not None
                    first_read_event_params: dict[str, str] = {
                        "event_type": event_type_for(
                            exam_domain.ExamAnalysisReadByCounselor
                        ),
                        "exam_id": exam_id,
                    }
                    first_read_event_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type = :event_type "
                            "AND payload->'data'->>'exam_analysis_id' = :exam_id"
                        ),
                        first_read_event_params,
                    )
                    assert first_read_event_count == 0

                read_counselor_list = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    headers=counselor_headers,
                )
                assert read_counselor_list.status_code == 200
                assert (
                    read_counselor_list.json()["data"]["items"][0]["read_status"]
                    == "read"
                )

                read_counselor_unread_params: dict[str, str] = {
                    "read_filter": "unread"
                }
                read_counselor_unread = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params=read_counselor_unread_params,
                    headers=counselor_headers,
                )
                assert read_counselor_unread.status_code == 200
                assert read_counselor_unread.json()["data"]["items"] == []

                read_counselor_read_params: dict[str, str] = {
                    "read_filter": "read"
                }
                read_counselor_read = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params=read_counselor_read_params,
                    headers=counselor_headers,
                )
                assert read_counselor_read.status_code == 200
                assert [
                    item["id"]
                    for item in read_counselor_read.json()["data"]["items"]
                ] == [exam_id]

                read_counselor_all_params: dict[str, str] = {
                    "read_filter": "all"
                }
                read_counselor_all = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    params=read_counselor_all_params,
                    headers=counselor_headers,
                )
                assert read_counselor_all.status_code == 200
                assert [
                    item["id"]
                    for item in read_counselor_all.json()["data"]["items"]
                ] == [exam_id]

                repeated_counselor_report = await client.get(
                    f"/v1/exam-analyses/{exam_id}/report",
                    headers=counselor_headers,
                )
                assert repeated_counselor_report.status_code == 200
                async with session_maker() as session:
                    preserved_read_at = await session.scalar(
                        sa.select(ExamAnalysisModel.counselor_read_at).where(
                            ExamAnalysisModel.id
                            == exam_domain.ExamAnalysisId(UUID(exam_id))
                        )
                    )
                    assert preserved_read_at == first_read_at
                    repeated_event_params: dict[str, str] = {
                        "event_type": event_type_for(
                            exam_domain.ExamAnalysisReadByCounselor
                        ),
                        "exam_id": exam_id,
                    }
                    repeated_event_count = await session.scalar(
                        sa.text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type = :event_type "
                            "AND payload->'data'->>'exam_analysis_id' = :exam_id"
                        ),
                        repeated_event_params,
                    )
                    assert repeated_event_count == 0

                unassigned_admin_list = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    headers=admin_headers,
                )
                assert unassigned_admin_list.status_code == 403

                counselor_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}",
                    headers=counselor_headers,
                )
                assert counselor_detail.status_code == 403

                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(StudentRelationModel)
                        .where(StudentRelationModel.student_id == student_a)
                        .values(
                            {
                                StudentRelationModel.assigned_counselor_id: relations_domain.CounselorId(
                                    admin_id
                                ),
                                StudentRelationModel.assigned_at: now,
                                StudentRelationModel.updated_at: now,
                            }
                        )
                    )

                assigned_admin_report = await client.get(
                    f"/v1/exam-analyses/{exam_id}/report",
                    headers=admin_headers,
                )
                assert assigned_admin_report.status_code == 200
                assigned_admin_subject_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    headers=admin_headers,
                )
                assert assigned_admin_subject_detail.status_code == 200

                assigned_admin_list = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    headers=admin_headers,
                )
                assert assigned_admin_list.status_code == 200
                assert [
                    item["id"]
                    for item in assigned_admin_list.json()["data"]["items"]
                ] == [exam_id]
                assert (
                    assigned_admin_list.json()["data"]["items"][0]["read_status"]
                    == "read"
                )

                former_counselor_report = await client.get(
                    f"/v1/exam-analyses/{exam_id}/report",
                    headers=counselor_headers,
                )
                assert former_counselor_report.status_code == 403
                former_counselor_list = await client.get(
                    f"/v1/exam-analyses/students/{student_a}",
                    headers=counselor_headers,
                )
                assert former_counselor_list.status_code == 403

                admin_detail = await client.get(
                    f"/v1/exam-analyses/{exam_id}",
                    headers=admin_headers,
                )
                assert admin_detail.status_code == 403

                # Unversioned read endpoint
                unversioned_get = await client.get(
                    f"/exam-analyses/{exam_id}",
                    headers=headers_a,
                )
                assert unversioned_get.status_code == 404

                # -----------------------------------------------------------
                # 8. Optimistic Concurrency Control (OCC)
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
                # 9. Ownership / Authorization Isolation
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
                # 10. Post-Completion Immutability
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

                completed_subject_delete = await client.delete(
                    f"/v1/exam-analyses/{exam_id}/subjects/{subject_catalog_id}",
                    params={"version": 5},
                    headers=headers_a,
                )
                assert completed_subject_delete.status_code == 409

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

                # Completed analyses reject header updates and deletion too.
                header_update_resp = await client.patch(
                    f"/v1/exam-analyses/{exam_id}",
                    json={"version": 5, "title": "Forbidden update"},
                    headers=headers_a,
                )
                assert header_update_resp.status_code == 409

                delete_resp = await client.delete(
                    f"/v1/exam-analyses/{exam_id}",
                    headers=headers_a,
                )
                assert delete_resp.status_code == 409

                # -----------------------------------------------------------
                # 11. OpenAPI Schema Verification
                # -----------------------------------------------------------
                openapi = (await client.get("/openapi.json")).json()
                paths: dict[str, Any] = openapi["paths"]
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
                assert "/v1/exam-analyses/students/{student_id}" in paths
                assert "/v1/exam-analyses/students/unread-status/query" in paths

                own_list_operation: dict[str, Any] = paths["/v1/exam-analyses"][
                    "get"
                ]
                own_list_parameters: list[dict[str, Any]] = own_list_operation[
                    "parameters"
                ]
                assert {parameter["name"] for parameter in own_list_parameters} == {
                    "status",
                    "period",
                    "cursor",
                    "limit",
                }
                own_period_parameter = next(
                    parameter
                    for parameter in own_list_parameters
                    if parameter["name"] == "period"
                )
                own_period_array_schema = next(
                    candidate
                    for candidate in own_period_parameter["schema"]["anyOf"]
                    if candidate.get("type") == "array"
                )
                assert own_period_array_schema["maxItems"] == 12
                assert openapi["components"]["schemas"][
                    "StudentExamAnalysisStatus"
                ]["enum"] == ["draft", "processing", "completed"]
                assert set(own_list_operation["responses"]) >= {
                    "200",
                    "400",
                    "401",
                    "403",
                    "422",
                }
                student_list_operation: dict[str, Any] = paths[
                    "/v1/exam-analyses/students/{student_id}"
                ]["get"]
                student_list_parameters: list[dict[str, Any]] = (
                    student_list_operation["parameters"]
                )
                student_list_parameter_names = {
                    parameter["name"] for parameter in student_list_parameters
                }
                assert "period" in student_list_parameter_names
                assert "read_filter" in student_list_parameter_names
                assert "status" not in student_list_parameter_names
                assert "exam_date_from" not in student_list_parameter_names
                assert "exam_date_to" not in student_list_parameter_names
                assert openapi["components"]["schemas"][
                    "ExamAnalysisReadFilter"
                ]["enum"] == ["all", "read", "unread", "unassigned"]
                assert set(student_list_operation["responses"]) >= {
                    "200",
                    "400",
                    "401",
                    "403",
                    "422",
                }
                unread_status_operation: dict[str, Any] = paths[
                    "/v1/exam-analyses/students/unread-status/query"
                ]["post"]
                assert set(unread_status_operation["responses"]) == {
                    "200",
                    "401",
                    "403",
                    "422",
                }
                own_list_success_schema: dict[str, Any] = own_list_operation[
                    "responses"
                ]["200"]["content"]["application/json"]["schema"]
                assert own_list_success_schema["$ref"].endswith(
                    "HTTPResponse_ExamAnalysisSummaryPageOut_"
                )
                counselor_list_success_schema: dict[str, Any] = (
                    student_list_operation["responses"]["200"]["content"][
                        "application/json"
                    ]["schema"]
                )
                assert counselor_list_success_schema["$ref"].endswith(
                    "HTTPResponse_CounselorExamAnalysisSummaryPageOut_"
                )

                detail_operation: dict[str, Any] = paths[
                    "/v1/exam-analyses/{exam_analysis_id}"
                ]["get"]
                detail_parameters: list[dict[str, Any]] = detail_operation[
                    "parameters"
                ]
                assert all(
                    parameter["name"] != "view" for parameter in detail_parameters
                )
                detail_success_schema: dict[str, Any] = detail_operation["responses"][
                    "200"
                ]["content"]["application/json"]["schema"]
                subject_detail_operation: dict[str, Any] = paths[
                    "/v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}"
                ]["get"]
                assert subject_detail_operation["summary"] == (
                    "Get subject question details"
                )
                assert subject_detail_operation["responses"]["200"]["description"] == (
                    "Subject question details retrieved."
                )
                assert set(subject_detail_operation["responses"]) >= {
                    "200",
                    "401",
                    "403",
                    "404",
                    "422",
                }
                subject_delete_operation: dict[str, Any] = paths[
                    "/v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}"
                ]["delete"]
                assert subject_delete_operation["summary"] == (
                    "Delete subject result from draft exam analysis"
                )
                assert subject_delete_operation["responses"]["200"]["description"] == (
                    "Subject result deleted."
                )
                assert {
                    parameter["name"]: parameter["in"]
                    for parameter in subject_delete_operation["parameters"]
                } == {
                    "exam_analysis_id": "path",
                    "subject_id": "path",
                    "version": "query",
                }
                assert set(subject_delete_operation["responses"]) >= {
                    "200",
                    "401",
                    "403",
                    "404",
                    "409",
                    "422",
                }
                subject_detail_success_schema: dict[str, Any] = (
                    subject_detail_operation["responses"]["200"]["content"][
                        "application/json"
                    ]["schema"]
                )
                report_success_schema: dict[str, Any] = paths[
                    "/v1/exam-analyses/{exam_analysis_id}/report"
                ]["get"]["responses"]["200"]["content"]["application/json"][
                    "schema"
                ]
                assert detail_success_schema["$ref"].endswith(
                    "HTTPResponse_ExamAnalysisDetailOut_"
                )
                subject_upsert_success_schema: dict[str, Any] = paths[
                    "/v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}"
                ]["put"]["responses"]["200"]["content"]["application/json"]["schema"]
                assert subject_upsert_success_schema["$ref"].endswith(
                    "HTTPResponse_ExamAnalysisDetailOut_"
                )
                assert subject_detail_success_schema["$ref"].endswith(
                    "HTTPResponse_SubjectQuestionDetailOut_"
                )
                assert report_success_schema["$ref"].endswith(
                    "HTTPResponse_ExamAnalysisReportOut_"
                )
                schemas: dict[str, Any] = openapi["components"]["schemas"]
                response_schema_name = report_success_schema["$ref"].split("/")[-1]
                response_schema: dict[str, Any] = schemas[response_schema_name]
                report_out_ref: str = response_schema["properties"]["data"]["anyOf"][
                    0
                ]["$ref"]
                report_out_schema: dict[str, Any] = schemas[
                    report_out_ref.split("/")[-1]
                ]
                report_data_ref: str = report_out_schema["properties"]["report_data"][
                    "$ref"
                ]
                report_data_schema: dict[str, Any] = schemas[
                    report_data_ref.split("/")[-1]
                ]
                assert report_data_schema["additionalProperties"] is False
                assert {
                    "title",
                    "summary",
                    "subjects",
                    "reason_distribution",
                    "category_distribution",
                    "topic_distribution",
                } <= set(report_data_schema["required"])

                summary_ref: str = report_data_schema["properties"]["summary"][
                    "$ref"
                ]
                summary_schema: dict[str, Any] = schemas[summary_ref.split("/")[-1]]
                assert summary_schema["additionalProperties"] is False
                subject_ref: str = report_data_schema["properties"]["subjects"][
                    "items"
                ]["$ref"]
                subject_schema: dict[str, Any] = schemas[subject_ref.split("/")[-1]]
                assert subject_schema["additionalProperties"] is False
                assert subject_schema["properties"]["percentage"]["type"] == "number"

                overall_reason_schema: dict[str, Any] = report_data_schema[
                    "properties"
                ]["reason_distribution"]
                assert overall_reason_schema["additionalProperties"]["type"] == "integer"
                assert overall_reason_schema["propertyNames"]["$ref"].endswith(
                    "/QuestionReason"
                )
                overall_topic_schema: dict[str, Any] = report_data_schema[
                    "properties"
                ]["topic_distribution"]
                assert overall_topic_schema["additionalProperties"]["type"] == "integer"
                assert overall_topic_schema["propertyNames"]["format"] == "uuid"
                for schema in (subject_schema,):
                    reason_schema: dict[str, Any] = schema["properties"][
                        "reason_distribution"
                    ]
                    assert reason_schema["additionalProperties"]["type"] == "integer"
                    assert reason_schema["propertyNames"]["$ref"].endswith(
                        "/QuestionReason"
                    )
                    topic_schema: dict[str, Any] = schema["properties"][
                        "topic_distribution"
                    ]
                    assert topic_schema["additionalProperties"]["type"] == "integer"
                    assert topic_schema["propertyNames"]["format"] == "uuid"

                subject_conflict: dict[str, Any] = paths[
                    "/v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}"
                ]["put"]["responses"]["409"]
                question_conflict: dict[str, Any] = paths[
                    "/v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}/questions"
                ]["put"]["responses"]["409"]
                completion_conflict: dict[str, Any] = paths[
                    "/v1/exam-analyses/{exam_analysis_id}/complete"
                ]["post"]["responses"]["409"]
                assert "Only draft exam analyses" in subject_conflict["description"]
                assert "Only draft exam analyses" in question_conflict["description"]
                assert "Only draft exam analyses" in completion_conflict["description"]

        finally:
            app.dependency_overrides.pop(get_session_maker, None)

    asyncio.run(scenario())


@pytest.mark.e2e
def test_completed_exam_comparison(
    exam_analysis_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(exam_analysis_containers)

    async def scenario() -> None:
        student_id = exam_domain.UserId(uuid4())
        other_student_id = exam_domain.UserId(uuid4())
        counselor_id = uuid4()
        unassigned_counselor_id = uuid4()
        admin_id = uuid4()
        first_exam_id = exam_domain.ExamAnalysisId(uuid4())
        second_exam_id = exam_domain.ExamAnalysisId(uuid4())
        draft_exam_id = exam_domain.ExamAnalysisId(uuid4())
        other_student_exam_id = exam_domain.ExamAnalysisId(uuid4())
        missing_report_exam_id = exam_domain.ExamAnalysisId(uuid4())
        first_subject_id = exam_domain.SubjectId(uuid4())
        second_subject_id = exam_domain.SubjectId(uuid4())
        non_common_subject_id = exam_domain.SubjectId(uuid4())
        now = datetime.now(UTC)

        first_report: dict[str, Any] = {
            "subjects": [
                {
                    "subject_id": str(first_subject_id),
                    "percentage": 10.0,
                },
                {
                    "subject_id": str(second_subject_id),
                    "percentage": 20.0,
                },
                {
                    "subject_id": str(non_common_subject_id),
                    "percentage": 70.0,
                },
            ]
        }
        second_report: dict[str, Any] = {
            "subjects": [
                {
                    "subject_id": str(first_subject_id),
                    "percentage": 30.0,
                },
                {
                    "subject_id": str(second_subject_id),
                    "percentage": 40.0,
                },
            ]
        }
        other_student_report: dict[str, Any] = {
            "subjects": [
                {
                    "subject_id": str(first_subject_id),
                    "percentage": 50.0,
                },
                {
                    "subject_id": str(second_subject_id),
                    "percentage": 60.0,
                },
            ]
        }
        analysis_rows: list[dict[object, Any]] = [
            {
                ExamAnalysisModel.id: first_exam_id,
                ExamAnalysisModel.student_id: student_id,
                ExamAnalysisModel.title: "Later Exam",
                ExamAnalysisModel.exam_date: date(2026, 9, 20),
                ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.COMPLETED,
                ExamAnalysisModel.version: 1,
                ExamAnalysisModel.completed_at: now,
                ExamAnalysisModel.created_at: now,
                ExamAnalysisModel.updated_at: now,
            },
            {
                ExamAnalysisModel.id: second_exam_id,
                ExamAnalysisModel.student_id: student_id,
                ExamAnalysisModel.title: "Earlier Exam",
                ExamAnalysisModel.exam_date: date(2026, 9, 10),
                ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.COMPLETED,
                ExamAnalysisModel.version: 1,
                ExamAnalysisModel.completed_at: now,
                ExamAnalysisModel.created_at: now,
                ExamAnalysisModel.updated_at: now,
            },
            {
                ExamAnalysisModel.id: draft_exam_id,
                ExamAnalysisModel.student_id: student_id,
                ExamAnalysisModel.title: "Draft Exam",
                ExamAnalysisModel.exam_date: date(2026, 9, 21),
                ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.DRAFT,
                ExamAnalysisModel.version: 1,
                ExamAnalysisModel.completed_at: None,
                ExamAnalysisModel.created_at: now,
                ExamAnalysisModel.updated_at: now,
            },
            {
                ExamAnalysisModel.id: other_student_exam_id,
                ExamAnalysisModel.student_id: other_student_id,
                ExamAnalysisModel.title: "Other Student Exam",
                ExamAnalysisModel.exam_date: date(2026, 9, 15),
                ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.COMPLETED,
                ExamAnalysisModel.version: 1,
                ExamAnalysisModel.completed_at: now,
                ExamAnalysisModel.created_at: now,
                ExamAnalysisModel.updated_at: now,
            },
            {
                ExamAnalysisModel.id: missing_report_exam_id,
                ExamAnalysisModel.student_id: student_id,
                ExamAnalysisModel.title: "Missing Report Exam",
                ExamAnalysisModel.exam_date: date(2026, 9, 25),
                ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.COMPLETED,
                ExamAnalysisModel.version: 1,
                ExamAnalysisModel.completed_at: now,
                ExamAnalysisModel.created_at: now,
                ExamAnalysisModel.updated_at: now,
            },
        ]
        report_rows: list[dict[object, Any]] = [
            {
                ExamAnalysisReportModel.exam_analysis_id: first_exam_id,
                ExamAnalysisReportModel.student_id: student_id,
                ExamAnalysisReportModel.exam_date: date(2026, 9, 20),
                ExamAnalysisReportModel.report_data: first_report,
                ExamAnalysisReportModel.created_at: now,
                ExamAnalysisReportModel.updated_at: now,
            },
            {
                ExamAnalysisReportModel.exam_analysis_id: second_exam_id,
                ExamAnalysisReportModel.student_id: student_id,
                ExamAnalysisReportModel.exam_date: date(2026, 9, 10),
                ExamAnalysisReportModel.report_data: second_report,
                ExamAnalysisReportModel.created_at: now,
                ExamAnalysisReportModel.updated_at: now,
            },
            {
                ExamAnalysisReportModel.exam_analysis_id: other_student_exam_id,
                ExamAnalysisReportModel.student_id: other_student_id,
                ExamAnalysisReportModel.exam_date: date(2026, 9, 15),
                ExamAnalysisReportModel.report_data: other_student_report,
                ExamAnalysisReportModel.created_at: now,
                ExamAnalysisReportModel.updated_at: now,
            },
        ]
        async with session_maker.begin() as session:
            await session.execute(sa.insert(ExamAnalysisModel).values(analysis_rows))
            await session.execute(
                sa.insert(ExamAnalysisReportModel).values(report_rows)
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

        student_headers = _headers(student_id, identity_domain.PlatformRole.USER)
        other_student_headers = _headers(
            other_student_id, identity_domain.PlatformRole.USER
        )
        counselor_headers = _headers(
            counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        unassigned_counselor_headers = _headers(
            unassigned_counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        admin_headers = _headers(admin_id, identity_domain.PlatformRole.ADMIN)
        comparison_payload: dict[str, Any] = {
            "exam_analysis_ids": [str(first_exam_id), str(second_exam_id)],
            "subject_ids": [str(second_subject_id), str(first_subject_id)],
        }

        app.dependency_overrides[get_session_maker] = lambda: session_maker
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                unauthenticated = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=comparison_payload,
                )
                assert unauthenticated.status_code == 401

                student_response = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=comparison_payload,
                    headers=student_headers,
                )
                assert student_response.status_code == 200
                comparison_data = student_response.json()["data"]
                assert comparison_data["student_id"] == str(student_id)
                assert [
                    exam["exam_analysis_id"] for exam in comparison_data["exams"]
                ] == [str(second_exam_id), str(first_exam_id)]
                assert [item["subject_id"] for item in comparison_data["series"]] == [
                    str(second_subject_id),
                    str(first_subject_id),
                ]
                assert [
                    point["percentage"]
                    for point in comparison_data["series"][0]["points"]
                ] == [40.0, 20.0]
                assert [
                    point["exam_analysis_id"]
                    for point in comparison_data["series"][0]["points"]
                ] == [str(second_exam_id), str(first_exam_id)]

                assigned_counselor = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=comparison_payload,
                    headers=counselor_headers,
                )
                assert assigned_counselor.status_code == 200
                unassigned_counselor = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=comparison_payload,
                    headers=unassigned_counselor_headers,
                )
                assert unassigned_counselor.status_code == 403
                unassigned_admin = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=comparison_payload,
                    headers=admin_headers,
                )
                assert unassigned_admin.status_code == 403
                other_student = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=comparison_payload,
                    headers=other_student_headers,
                )
                assert other_student.status_code == 403

                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(StudentRelationModel)
                        .where(StudentRelationModel.student_id == student_id)
                        .values(
                            {
                                StudentRelationModel.assigned_counselor_id: relations_domain.CounselorId(
                                    admin_id
                                ),
                                StudentRelationModel.assigned_at: now,
                                StudentRelationModel.updated_at: now,
                            }
                        )
                    )
                assigned_admin = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=comparison_payload,
                    headers=admin_headers,
                )
                assert assigned_admin.status_code == 200
                former_counselor = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=comparison_payload,
                    headers=counselor_headers,
                )
                assert former_counselor.status_code == 403

                missing_exam_payload: dict[str, Any] = {
                    **comparison_payload,
                    "exam_analysis_ids": [str(first_exam_id), str(uuid4())],
                }
                missing_exam = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=missing_exam_payload,
                    headers=student_headers,
                )
                assert missing_exam.status_code == 404
                missing_report_payload: dict[str, Any] = {
                    **comparison_payload,
                    "exam_analysis_ids": [
                        str(first_exam_id),
                        str(missing_report_exam_id),
                    ],
                }
                missing_report = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=missing_report_payload,
                    headers=student_headers,
                )
                assert missing_report.status_code == 404
                draft_payload: dict[str, Any] = {
                    **comparison_payload,
                    "exam_analysis_ids": [str(first_exam_id), str(draft_exam_id)],
                }
                draft_response = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=draft_payload,
                    headers=student_headers,
                )
                assert draft_response.status_code == 409
                mixed_student_payload: dict[str, Any] = {
                    **comparison_payload,
                    "exam_analysis_ids": [
                        str(first_exam_id),
                        str(other_student_exam_id),
                    ],
                }
                mixed_student = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=mixed_student_payload,
                    headers=student_headers,
                )
                assert mixed_student.status_code == 400
                non_common_subject_payload: dict[str, Any] = {
                    **comparison_payload,
                    "subject_ids": [
                        str(first_subject_id),
                        str(non_common_subject_id),
                    ],
                }
                non_common_subject = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=non_common_subject_payload,
                    headers=student_headers,
                )
                assert non_common_subject.status_code == 400

                duplicate_exams_payload: dict[str, Any] = {
                    **comparison_payload,
                    "exam_analysis_ids": [str(first_exam_id), str(first_exam_id)],
                }
                duplicate_exams = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=duplicate_exams_payload,
                    headers=student_headers,
                )
                assert duplicate_exams.status_code == 422
                duplicate_subjects_payload: dict[str, Any] = {
                    **comparison_payload,
                    "subject_ids": [str(first_subject_id), str(first_subject_id)],
                }
                duplicate_subjects = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=duplicate_subjects_payload,
                    headers=student_headers,
                )
                assert duplicate_subjects.status_code == 422
                one_exam_payload: dict[str, Any] = {
                    **comparison_payload,
                    "exam_analysis_ids": [str(first_exam_id)],
                }
                one_exam = await client.post(
                    "/v1/exam-analyses/comparison",
                    json=one_exam_payload,
                    headers=student_headers,
                )
                assert one_exam.status_code == 422

                openapi = (await client.get("/openapi.json")).json()
                comparison_operation: dict[str, Any] = openapi["paths"][
                    "/v1/exam-analyses/comparison"
                ]["post"]
                assert comparison_operation["summary"] == (
                    "Compare completed exam analyses"
                )
                assert comparison_operation["responses"]["200"]["description"] == (
                    "Exam analysis comparison retrieved."
                )
                assert set(comparison_operation["responses"]) >= {
                    "200",
                    "400",
                    "401",
                    "403",
                    "404",
                    "409",
                    "422",
                }
                comparison_success_schema: dict[str, Any] = comparison_operation[
                    "responses"
                ]["200"]["content"]["application/json"]["schema"]
                assert comparison_success_schema["$ref"].endswith(
                    "HTTPResponse_ExamComparisonOut_"
                )
        finally:
            app.dependency_overrides.pop(get_session_maker, None)

    asyncio.run(scenario())


@pytest.mark.e2e
def test_batch_unread_exam_analysis_statuses(
    exam_analysis_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(exam_analysis_containers)

    async def scenario() -> None:
        counselor_id = uuid4()
        unread_student_id = uuid4()
        read_student_id = uuid4()
        draft_student_id = uuid4()
        empty_student_id = uuid4()
        pre_assignment_unread_student_id = uuid4()
        unassigned_student_id = uuid4()
        now = datetime.now(UTC)
        assigned_student_ids = (
            unread_student_id,
            read_student_id,
            draft_student_id,
            empty_student_id,
            pre_assignment_unread_student_id,
        )
        unread_analysis_id = exam_domain.ExamAnalysisId(uuid4())

        async with session_maker.begin() as session:
            relation_values: list[dict[object, object]] = [
                {
                    StudentRelationModel.student_id: relations_domain.StudentId(
                        student_id
                    ),
                    StudentRelationModel.assigned_counselor_id: (
                        relations_domain.CounselorId(counselor_id)
                    ),
                    StudentRelationModel.assigned_at: now,
                    StudentRelationModel.created_at: now,
                    StudentRelationModel.updated_at: now,
                }
                for student_id in assigned_student_ids
            ]
            await session.execute(sa.insert(StudentRelationModel).values(relation_values))

            analysis_values: list[dict[object, object]] = [
                {
                    ExamAnalysisModel.id: unread_analysis_id,
                    ExamAnalysisModel.student_id: exam_domain.UserId(
                        unread_student_id
                    ),
                    ExamAnalysisModel.title: "Unread completed exam",
                    ExamAnalysisModel.exam_date: now.date(),
                    ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.COMPLETED,
                    ExamAnalysisModel.version: 1,
                    ExamAnalysisModel.completed_at: now,
                    ExamAnalysisModel.counselor_read_at: None,
                    ExamAnalysisModel.created_at: now,
                    ExamAnalysisModel.updated_at: now,
                },
                {
                    ExamAnalysisModel.id: exam_domain.ExamAnalysisId(uuid4()),
                    ExamAnalysisModel.student_id: exam_domain.UserId(
                        pre_assignment_unread_student_id
                    ),
                    ExamAnalysisModel.title: "Pre-assignment unread exam",
                    ExamAnalysisModel.exam_date: (now - timedelta(days=1)).date(),
                    ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.COMPLETED,
                    ExamAnalysisModel.version: 1,
                    ExamAnalysisModel.completed_at: now - timedelta(days=1),
                    ExamAnalysisModel.counselor_read_at: None,
                    ExamAnalysisModel.created_at: now - timedelta(days=1),
                    ExamAnalysisModel.updated_at: now - timedelta(days=1),
                },
                {
                    ExamAnalysisModel.id: exam_domain.ExamAnalysisId(uuid4()),
                    ExamAnalysisModel.student_id: exam_domain.UserId(read_student_id),
                    ExamAnalysisModel.title: "Read completed exam",
                    ExamAnalysisModel.exam_date: now.date(),
                    ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.COMPLETED,
                    ExamAnalysisModel.version: 1,
                    ExamAnalysisModel.completed_at: now,
                    ExamAnalysisModel.counselor_read_at: now,
                    ExamAnalysisModel.created_at: now,
                    ExamAnalysisModel.updated_at: now,
                },
                {
                    ExamAnalysisModel.id: exam_domain.ExamAnalysisId(uuid4()),
                    ExamAnalysisModel.student_id: exam_domain.UserId(draft_student_id),
                    ExamAnalysisModel.title: "Draft exam",
                    ExamAnalysisModel.exam_date: now.date(),
                    ExamAnalysisModel.status: exam_domain.ExamAnalysisStatus.DRAFT,
                    ExamAnalysisModel.version: 1,
                    ExamAnalysisModel.completed_at: None,
                    ExamAnalysisModel.counselor_read_at: None,
                    ExamAnalysisModel.created_at: now,
                    ExamAnalysisModel.updated_at: now,
                },
            ]
            await session.execute(sa.insert(ExamAnalysisModel).values(analysis_values))

        endpoint = "/v1/exam-analyses/students/unread-status/query"
        counselor_headers = _headers(
            counselor_id, identity_domain.PlatformRole.COUNSELOR
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                payload: dict[str, object] = {
                    "student_ids": [
                        str(read_student_id),
                        str(unread_student_id),
                        str(draft_student_id),
                        str(empty_student_id),
                        str(pre_assignment_unread_student_id),
                    ]
                }
                response = await client.post(
                    endpoint, headers=counselor_headers, json=payload
                )
                assert response.status_code == 200, response.text
                assert response.json()["data"]["items"] == [
                    {
                        "student_id": str(read_student_id),
                        "has_unread_exam_analysis": False,
                    },
                    {
                        "student_id": str(unread_student_id),
                        "has_unread_exam_analysis": True,
                    },
                    {
                        "student_id": str(draft_student_id),
                        "has_unread_exam_analysis": False,
                    },
                    {
                        "student_id": str(empty_student_id),
                        "has_unread_exam_analysis": False,
                    },
                    {
                        "student_id": str(pre_assignment_unread_student_id),
                        "has_unread_exam_analysis": False,
                    },
                ]

                async with session_maker() as session:
                    assert await session.scalar(
                        sa.select(ExamAnalysisModel.counselor_read_at).where(
                            ExamAnalysisModel.id == unread_analysis_id
                        )
                    ) is None

                async with session_maker.begin() as session:
                    await session.execute(sa.text("SET LOCAL enable_seqscan = off"))
                    explain_params: dict[str, Any] = {
                        "student_a": unread_student_id,
                        "student_b": read_student_id,
                    }
                    explain_rows = (
                        (
                            await session.execute(
                                sa.text(
                                    "EXPLAIN (ANALYZE, BUFFERS) "
                                    "SELECT DISTINCT student_id FROM exam_analyses "
                                    "WHERE student_id IN (:student_a, :student_b) "
                                    "AND status = 'COMPLETED' "
                                    "AND counselor_read_at IS NULL"
                                ),
                                explain_params,
                            )
                        )
                        .tuples()
                        .all()
                    )
                    explain_plan = "\n".join(row[0] for row in explain_rows)
                    assert "ix_exam_analyses_student_status" in explain_plan

                unauthorized_payload: dict[str, object] = {
                    "student_ids": [
                        str(unread_student_id),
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
                        unread_student_id, identity_domain.PlatformRole.USER
                    ),
                    json={"student_ids": [str(unread_student_id)]},
                )
                assert student_forbidden.status_code == 403

                invalid_payloads: tuple[dict[str, object], ...] = (
                    {"student_ids": []},
                    {
                        "student_ids": [
                            str(unread_student_id),
                            str(unread_student_id),
                        ]
                    },
                    {"student_ids": [str(uuid4()) for _ in range(101)]},
                )
                for invalid_payload in invalid_payloads:
                    invalid = await client.post(
                        endpoint, headers=counselor_headers, json=invalid_payload
                    )
                    assert invalid.status_code == 422

                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(ExamAnalysisModel)
                        .where(ExamAnalysisModel.id == unread_analysis_id)
                        .values({ExamAnalysisModel.counselor_read_at: now})
                    )
                after_read = await client.post(
                    endpoint,
                    headers=counselor_headers,
                    json={"student_ids": [str(unread_student_id)]},
                )
                assert after_read.status_code == 200, after_read.text
                assert after_read.json()["data"]["items"][0][
                    "has_unread_exam_analysis"
                ] is False
        finally:
            app.dependency_overrides.pop(get_session_maker, None)

    asyncio.run(scenario())
