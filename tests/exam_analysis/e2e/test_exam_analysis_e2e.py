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
from src.modules.counselor_relations import domain as relations_domain
from src.modules.counselor_relations.infra.db_models import StudentRelationModel
from src.modules.events import event_type_for
from src.modules.events.application.serialization import deserialize_envelope
from src.modules.events.infrastructure.db_models import OutboxEvent
from src.modules.exam_analysis import domain as exam_domain
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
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
def test_exam_analysis_scheduled_exams_full_lifecycle_and_openapi(
    exam_analysis_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(exam_analysis_containers)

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

        # Catalog items from bundled manifests:
        # SUBJECTs:
        math_subject_id = UUID(
            "01a03939-58c4-7305-9dba-dea380ee961d"
        )  # ریاضی (SUBJECT)
        physics_subject_id = UUID(
            "01a11747-4e11-7eba-bb16-9f318d3666b0"
        )  # فیزیک (SUBJECT)
        # Grade 10 COURSEs & SECTIONs:
        math_10_course_id = UUID("01a03939-58d0-7000-8000-000000000010")
        math_10_sec_1 = UUID("01a03939-58d0-7000-8000-000000000012")
        physics_10_sec_1 = UUID("01a11747-4e20-7000-8000-000000000012")
        # Grade 11 COURSE & SECTIONs:
        math_11_course_id = UUID("01a03939-58c5-79f6-abcf-c421d7291dff")
        math_11_sec_1 = UUID("01a03939-58ce-7182-8113-970d45957c34")  # مفهوم تابع
        math_11_sec_2 = UUID("01a03939-58cf-7a31-9d81-db70b1da5cdf")  # انواع تابع
        physics_11_sec_1 = UUID("01a11747-4e14-7810-ae07-88c501cd4290")  # بار الکتریکی
        physics_11_sec_2 = UUID("01a11747-4e15-72f9-8621-cf81a62b3268")  # قانون کولن
        # Grade 12 Math COURSEs & SECTIONs:
        calc_12_sec_1 = UUID("01a03939-58d0-7000-8000-000000000022")  # حد بی‌نهایت
        physics_12_sec_1 = UUID("01a11747-4e20-7000-8000-000000000022")  # شناخت حرکت

        curriculum_11_math = UUID("0199a000-0000-7000-8000-000000000403")
        curriculum_12_math = UUID("0199a000-0000-7000-8000-000000000406")
        curriculum_11_hum = UUID("0199a000-0000-7000-8000-000000000405")

        student_11 = uuid4()
        student_12 = uuid4()
        student_hum = uuid4()
        counselor_id = uuid4()
        unassigned_counselor_id = uuid4()
        admin_id = uuid4()

        now = datetime.now(UTC)
        today_tehran = exam_domain.tehran_today(now)
        past_date_1 = today_tehran - timedelta(days=14)
        past_date_2 = today_tehran - timedelta(days=7)
        future_date = today_tehran + timedelta(days=7)

        async with session_maker.begin() as session:
            student_rows: list[tuple[UUID, UUID, int]] = [
                (student_11, curriculum_11_math, 1),
                (student_12, curriculum_12_math, 2),
                (student_hum, curriculum_11_hum, 3),
            ]
            for sid, cid, idx in student_rows:
                await session.execute(
                    sa.insert(AccountModel).values(
                        {
                            AccountModel.id: identity_domain.UserId(sid),
                            AccountModel.hashed_password: "seed-hash",
                            AccountModel.pending_password_hash: None,
                            AccountModel.phone_number: f"+9892000001{idx:02d}",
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
                            ProfileModel.user_id: identity_domain.UserId(sid),
                            ProfileModel.first_name: "Student",
                            ProfileModel.last_name: str(idx),
                            ProfileModel.avatar: "avatar",
                            ProfileModel.curriculum_id: identity_domain.CurriculumId(
                                cid
                            ),
                            ProfileModel.invitation_code: f"EXMSCH{idx:05d}",
                            ProfileModel.invited_by_user_id: None,
                        }
                    )
                )
            await session.execute(
                sa.insert(StudentRelationModel).values(
                    {
                        StudentRelationModel.student_id: relations_domain.StudentId(
                            student_11
                        ),
                        StudentRelationModel.assigned_counselor_id: (
                            relations_domain.CounselorId(counselor_id)
                        ),
                        StudentRelationModel.assigned_at: now - timedelta(hours=1),
                        StudentRelationModel.created_at: now - timedelta(hours=1),
                        StudentRelationModel.updated_at: now - timedelta(hours=1),
                    }
                )
            )

        headers_11 = _headers(student_11, identity_domain.PlatformRole.USER)
        headers_12 = _headers(student_12, identity_domain.PlatformRole.USER)
        headers_hum = _headers(student_hum, identity_domain.PlatformRole.USER)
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
                # 0. OpenAPI Schema Verification (no dead routes, new routes present)
                # -----------------------------------------------------------
                schema = app.openapi()
                paths: dict[str, Any] = schema["paths"]
                assert "/v1/exam-analyses/windows" not in paths
                assert "/v1/exam-analyses/windows/{window_id}" not in paths
                assert "patch" not in paths["/v1/exam-analyses/{exam_analysis_id}"]
                assert "/v1/exam-analyses/admin/exam-seasons" in paths
                assert (
                    "/v1/exam-analyses/admin/exam-seasons/{exam_season_id}/activate"
                    in paths
                )
                assert "/v1/exam-analyses/admin/exam-seasons/{exam_season_id}" in paths
                assert "/v1/exam-analyses/admin/scheduled-exams" in paths
                assert (
                    "/v1/exam-analyses/admin/scheduled-exams/{scheduled_exam_id}"
                    in paths
                )
                assert "/v1/exam-analyses/scheduled-exams" in paths
                assert "/v1/exam-analyses/scheduled-exams/{scheduled_exam_id}" in paths
                dropdown_params = [
                    param["name"]
                    for param in paths["/v1/exam-analyses/scheduled-exams"]["get"][
                        "parameters"
                    ]
                ]
                assert "academic_year" not in dropdown_params
                assert dropdown_params == ["provider"]

                # -----------------------------------------------------------
                # 1a. Admin Exam Season CRUD & Single-Active Enforcement
                # -----------------------------------------------------------
                current_jy, current_jm, _ = exam_domain.gregorian_to_jalali(
                    today_tehran
                )
                active_academic_year = current_jy - 1 if current_jm <= 2 else current_jy
                prev_academic_year = active_academic_year - 2
                prev_exam_date = today_tehran - timedelta(days=730)
                summer_exam_date = past_date_2 - timedelta(days=1)
                summer_year = exam_domain.gregorian_to_jalali(summer_exam_date)[0]

                non_admin_season = await client.post(
                    "/v1/exam-analyses/admin/exam-seasons",
                    headers=headers_11,
                    json={
                        "kind": "academic_year",
                        "jalali_year": active_academic_year,
                        "is_active": True,
                    },
                )
                assert non_admin_season.status_code == 403

                create_active_season = await client.post(
                    "/v1/exam-analyses/admin/exam-seasons",
                    headers=admin_headers,
                    json={
                        "kind": "academic_year",
                        "jalali_year": active_academic_year,
                        "is_active": True,
                    },
                )
                assert create_active_season.status_code == 201
                active_season = create_active_season.json()["data"]
                active_season_id: str = active_season["id"]
                active_season_title: str = exam_domain.format_exam_season_title(
                    exam_domain.ExamSeasonKind.ACADEMIC_YEAR, active_academic_year
                )
                assert active_season["title"] == active_season_title
                assert active_season["is_active"] is True

                # Duplicate (kind, jalali_year) -> 409
                dup_season = await client.post(
                    "/v1/exam-analyses/admin/exam-seasons",
                    headers=admin_headers,
                    json={
                        "kind": "academic_year",
                        "jalali_year": active_academic_year,
                        "is_active": False,
                    },
                )
                assert dup_season.status_code == 409

                # Create inactive previous academic year and inactive summer season
                create_prev_season = await client.post(
                    "/v1/exam-analyses/admin/exam-seasons",
                    headers=admin_headers,
                    json={
                        "kind": "academic_year",
                        "jalali_year": prev_academic_year,
                        "is_active": False,
                    },
                )
                assert create_prev_season.status_code == 201
                prev_season_id: str = create_prev_season.json()["data"]["id"]

                create_summer_season = await client.post(
                    "/v1/exam-analyses/admin/exam-seasons",
                    headers=admin_headers,
                    json={
                        "kind": "summer",
                        "jalali_year": summer_year,
                        "is_active": False,
                    },
                )
                assert create_summer_season.status_code == 201
                summer_season_data = create_summer_season.json()["data"]
                summer_season_id: str = summer_season_data["id"]
                assert summer_season_data[
                    "title"
                ] == exam_domain.format_exam_season_title(
                    exam_domain.ExamSeasonKind.SUMMER, summer_year
                )

                # Create & delete an unused inactive season -> 200
                create_temp_season = await client.post(
                    "/v1/exam-analyses/admin/exam-seasons",
                    headers=admin_headers,
                    json={
                        "kind": "summer",
                        "jalali_year": summer_year + 2,
                        "is_active": False,
                    },
                )
                assert create_temp_season.status_code == 201
                temp_season_id: str = create_temp_season.json()["data"]["id"]
                del_temp_season = await client.delete(
                    f"/v1/exam-analyses/admin/exam-seasons/{temp_season_id}",
                    headers=admin_headers,
                )
                assert del_temp_season.status_code == 200

                # Cannot delete active season -> 409
                del_active_season = await client.delete(
                    f"/v1/exam-analyses/admin/exam-seasons/{active_season_id}",
                    headers=admin_headers,
                )
                assert del_active_season.status_code == 409

                # List exam seasons -> active comes first
                list_seasons = await client.get(
                    "/v1/exam-analyses/admin/exam-seasons",
                    headers=admin_headers,
                )
                assert list_seasons.status_code == 200
                season_items = list_seasons.json()["data"]["items"]
                assert len(season_items) == 3
                assert season_items[0]["id"] == active_season_id
                assert season_items[0]["is_active"] is True

                # -----------------------------------------------------------
                # 1b. Admin Scheduled Exam CRUD + Uniform SUBJECT & Section Validation
                # -----------------------------------------------------------
                # Non-admin rejected
                non_admin_create = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=headers_11,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_1.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert non_admin_create.status_code == 403

                # Wrong-year exam_date for season -> 400
                wrong_year_exam = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": prev_exam_date.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert wrong_year_exam.status_code == 400

                # Create a past exam in the INACTIVE previous season (hidden & blocked for students)
                create_prev_season_exam = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": prev_season_id,
                        "exam_date": prev_exam_date.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert create_prev_season_exam.status_code == 201
                prev_season_exam_id: str = create_prev_season_exam.json()["data"]["id"]

                # Cannot delete inactive season while scheduled exams reference it -> 409
                del_used_season = await client.delete(
                    f"/v1/exam-analyses/admin/exam-seasons/{prev_season_id}",
                    headers=admin_headers,
                )
                assert del_used_season.status_code == 409

                # All grades (including Grade 11) MUST use SUBJECT, NOT COURSE -> 404
                g11_course_rejected = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_1.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_11_course_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert g11_course_rejected.status_code == 404

                # Grade 11 MUST NOT include Grade 10 section under math SUBJECT -> 404
                g11_cross_grade_rejected = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_1.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_10_sec_1)],
                            }
                        ],
                    },
                )
                assert g11_cross_grade_rejected.status_code == 404

                # Create Grade 11 Past Maze Exam #1 (2 subjects: Math + Physics with Grade 11 sections)
                create_g11_1 = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_1.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            },
                            {
                                "subject_id": str(physics_subject_id),
                                "total_questions": 10,
                                "display_order": 1,
                                "section_ids": [
                                    str(physics_11_sec_1),
                                    str(physics_11_sec_2),
                                ],
                            },
                        ],
                    },
                )
                assert create_g11_1.status_code == 201
                g11_exam_1 = create_g11_1.json()["data"]
                g11_exam_1_id: str = g11_exam_1["id"]
                assert g11_exam_1["provider"] == "maze"
                assert g11_exam_1["exam_season_id"] == active_season_id
                assert g11_exam_1["exam_season_title"] == active_season_title
                assert g11_exam_1["title"] == exam_domain.format_exam_title(
                    exam_domain.ExamProvider.MAZE, past_date_1
                )
                assert len(g11_exam_1["subjects"]) == 2

                # Duplicate (provider, curriculum_id, exam_date) -> 409
                dup_create = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_1.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert dup_create.status_code == 409

                # Create Grade 11 Past Maze Exam #2 (for comparison)
                create_g11_2 = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_2.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [
                                    str(math_11_sec_1),
                                    str(math_11_sec_2),
                                ],
                            },
                            {
                                "subject_id": str(physics_subject_id),
                                "total_questions": 10,
                                "display_order": 1,
                                "section_ids": [str(physics_11_sec_1)],
                            },
                        ],
                    },
                )
                assert create_g11_2.status_code == 201
                g11_exam_2_id: str = create_g11_2.json()["data"]["id"]

                # Create Grade 11 Past Ghalamchi Exam (different provider on same date ok!)
                create_g11_ghalamchi = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "ghalamchi",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_1.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 20,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert create_g11_ghalamchi.status_code == 201
                g11_ghalamchi_id: str = create_g11_ghalamchi.json()["data"]["id"]

                # Create Grade 11 Future Maze Exam (mutable & hidden from student dropdown)
                create_g11_future = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": future_date.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 15,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert create_g11_future.status_code == 201
                g11_future_id: str = create_g11_future.json()["data"]["id"]

                # Admin CANNOT update or delete past scheduled exam -> 409
                update_past = await client.put(
                    f"/v1/exam-analyses/admin/scheduled-exams/{g11_exam_1_id}",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": future_date.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 12,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert update_past.status_code == 409

                delete_past = await client.delete(
                    f"/v1/exam-analyses/admin/scheduled-exams/{g11_exam_1_id}",
                    headers=admin_headers,
                )
                assert delete_past.status_code == 409

                # Admin CAN update and delete future scheduled exam
                update_future = await client.put(
                    f"/v1/exam-analyses/admin/scheduled-exams/{g11_future_id}",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": (future_date + timedelta(days=1)).isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 25,
                                "display_order": 0,
                                "section_ids": [
                                    str(math_11_sec_1),
                                    str(math_11_sec_2),
                                ],
                            }
                        ],
                    },
                )
                assert update_future.status_code == 200
                assert (
                    update_future.json()["data"]["subjects"][0]["total_questions"] == 25
                )

                # Create a temporary future exam and delete it
                create_temp_future = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "ghalamchi",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": active_season_id,
                        "exam_date": (future_date + timedelta(days=2)).isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert create_temp_future.status_code == 201
                temp_future_id: str = create_temp_future.json()["data"]["id"]
                delete_future = await client.delete(
                    f"/v1/exam-analyses/admin/scheduled-exams/{temp_future_id}",
                    headers=admin_headers,
                )
                assert delete_future.status_code == 200

                # Grade 12 MUST use SUBJECT spanning Grades 10, 11, 12 sections (Konkur rule!)
                g12_course_rejected = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_12_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_1.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_10_course_id),
                                "total_questions": 40,
                                "display_order": 0,
                                "section_ids": [str(math_10_sec_1)],
                            }
                        ],
                    },
                )
                assert g12_course_rejected.status_code == 404

                create_g12 = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_12_math),
                        "exam_season_id": active_season_id,
                        "exam_date": past_date_1.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 40,
                                "display_order": 0,
                                "section_ids": [
                                    str(math_10_sec_1),
                                    str(math_11_sec_1),
                                    str(calc_12_sec_1),
                                ],
                            },
                            {
                                "subject_id": str(physics_subject_id),
                                "total_questions": 35,
                                "display_order": 1,
                                "section_ids": [
                                    str(physics_10_sec_1),
                                    str(physics_12_sec_1),
                                ],
                            },
                        ],
                    },
                )
                assert create_g12.status_code == 201
                g12_exam_id: str = create_g12.json()["data"]["id"]

                # Admin list scheduled exams with filters & pagination
                admin_list = await client.get(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    params={
                        "provider": "maze",
                        "exam_season_id": active_season_id,
                        "limit": 2,
                    },
                )
                assert admin_list.status_code == 200
                admin_page = admin_list.json()["data"]
                assert len(admin_page["items"]) == 2
                assert admin_page["next_cursor"] is not None

                # -----------------------------------------------------------
                # 2. Student Dropdown Discovery & Scheduled Exam Detail
                # -----------------------------------------------------------
                # Maze dropdown for student_11: ONLY active season past_date_1 & past_date_2
                # (hides inactive previous season AND future exam)
                maze_dropdown = await client.get(
                    "/v1/exam-analyses/scheduled-exams",
                    headers=headers_11,
                    params={"provider": "maze"},
                )
                assert maze_dropdown.status_code == 200
                maze_items = maze_dropdown.json()["data"]["items"]
                assert [item["id"] for item in maze_items] == [
                    g11_exam_2_id,
                    g11_exam_1_id,
                ]
                assert set(maze_items[0].keys()) == {
                    "id",
                    "provider",
                    "exam_season_id",
                    "exam_season_title",
                    "exam_date",
                    "title",
                }
                assert maze_items[0]["exam_season_title"] == active_season_title

                # Ghalamchi dropdown for student_11
                ghalamchi_dropdown = await client.get(
                    "/v1/exam-analyses/scheduled-exams",
                    headers=headers_11,
                    params={"provider": "ghalamchi"},
                )
                assert ghalamchi_dropdown.status_code == 200
                assert [
                    item["id"] for item in ghalamchi_dropdown.json()["data"]["items"]
                ] == [g11_ghalamchi_id]

                # Grade 12 student sees ONLY Grade 12 Maze exam
                g12_dropdown = await client.get(
                    "/v1/exam-analyses/scheduled-exams",
                    headers=headers_12,
                    params={"provider": "maze"},
                )
                assert g12_dropdown.status_code == 200
                assert [
                    item["id"] for item in g12_dropdown.json()["data"]["items"]
                ] == [g12_exam_id]

                # Scheduled exam detail accessible by matching student, denied for unrelated curriculum
                detail_ok = await client.get(
                    f"/v1/exam-analyses/scheduled-exams/{g11_exam_1_id}",
                    headers=headers_11,
                )
                assert detail_ok.status_code == 200
                assert len(detail_ok.json()["data"]["subjects"]) == 2

                detail_forbidden = await client.get(
                    f"/v1/exam-analyses/scheduled-exams/{g11_exam_1_id}",
                    headers=headers_hum,
                )
                assert detail_forbidden.status_code == 403

                # -----------------------------------------------------------
                # 3. Draft Creation, Restrictions, Deletion & Re-creation
                # -----------------------------------------------------------
                # Cannot start past exam from an INACTIVE season -> 400
                inactive_season_draft = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    json={"scheduled_exam_id": prev_season_exam_id},
                )
                assert inactive_season_draft.status_code == 400

                # Cannot start future exam -> 400
                future_draft = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    json={"scheduled_exam_id": g11_future_id},
                )
                assert future_draft.status_code == 400

                # Cannot start another curriculum's exam -> 403
                wrong_curr_draft = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    json={"scheduled_exam_id": g12_exam_id},
                )
                assert wrong_curr_draft.status_code == 403

                # Start draft for g11_exam_1
                draft_resp = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    json={"scheduled_exam_id": g11_exam_1_id},
                )
                assert draft_resp.status_code == 201
                draft_1 = draft_resp.json()["data"]
                analysis_1_id: str = draft_1["id"]
                assert draft_1["scheduled_exam_id"] == g11_exam_1_id
                assert draft_1["provider"] == "maze"
                assert draft_1["status"] == "draft"
                assert draft_1["version"] == 1

                # Dropdown now hides g11_exam_1 while draft exists
                dropdown_while_draft = await client.get(
                    "/v1/exam-analyses/scheduled-exams",
                    headers=headers_11,
                    params={"provider": "maze"},
                )
                assert [
                    item["id"] for item in dropdown_while_draft.json()["data"]["items"]
                ] == [g11_exam_2_id]

                # Single active draft enforced -> 409
                second_draft = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    json={"scheduled_exam_id": g11_exam_2_id},
                )
                assert second_draft.status_code == 409

                # Deleting draft releases both draft lock and scheduled exam dropdown option
                del_draft = await client.delete(
                    f"/v1/exam-analyses/{analysis_1_id}",
                    headers=headers_11,
                )
                assert del_draft.status_code == 200

                dropdown_after_delete = await client.get(
                    "/v1/exam-analyses/scheduled-exams",
                    headers=headers_11,
                    params={"provider": "maze"},
                )
                assert [
                    item["id"] for item in dropdown_after_delete.json()["data"]["items"]
                ] == [g11_exam_2_id, g11_exam_1_id]

                # Re-create draft for g11_exam_1
                draft_resp = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    json={"scheduled_exam_id": g11_exam_1_id},
                )
                assert draft_resp.status_code == 201
                analysis_1_id = draft_resp.json()["data"]["id"]
                version = draft_resp.json()["data"]["version"]

                # -----------------------------------------------------------
                # 4. Subject & Question Upserts (Derived total_questions & Strict Sections)
                # -----------------------------------------------------------
                # Subject not in scheduled exam -> 400
                bad_subj = await client.put(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{math_11_course_id}",
                    headers=headers_11,
                    json={
                        "correct": 5,
                        "wrong": 3,
                        "unanswered": 2,
                        "uncertain_correct": 1,
                        "version": version,
                    },
                )
                assert bad_subj.status_code == 400

                # Counts must sum to scheduled exam's fixed total_questions (10) -> 400
                bad_sum = await client.put(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{math_subject_id}",
                    headers=headers_11,
                    json={
                        "correct": 5,
                        "wrong": 3,
                        "unanswered": 1,
                        "uncertain_correct": 0,
                        "version": version,
                    },
                )
                assert bad_sum.status_code == 400

                # Upsert Math (total_questions=10 derived from schedule)
                upsert_math_1 = await client.put(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{math_subject_id}",
                    headers=headers_11,
                    json={
                        "correct": 7,
                        "wrong": 2,
                        "unanswered": 1,
                        "uncertain_correct": 1,
                        "version": version,
                    },
                )
                assert upsert_math_1.status_code == 200
                version = upsert_math_1.json()["data"]["version"]
                assert (
                    upsert_math_1.json()["data"]["subjects"][0]["total_questions"] == 10
                )

                # Section not allowed in g11_exam_1 for Math (math_11_sec_2 not in exam 1) -> 400
                bad_section = await client.put(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{math_subject_id}/questions",
                    headers=headers_11,
                    json={
                        "version": version,
                        "questions": [
                            {
                                "question_number": 1,
                                "section_id": str(math_11_sec_2),
                                "response_status": "wrong",
                                "reason": "forgotten",
                                "solution_understanding": "self_understood",
                            }
                        ],
                    },
                )
                assert bad_section.status_code == 400

                # Upsert valid questions for Math
                upsert_q_math_1 = await client.put(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{math_subject_id}/questions",
                    headers=headers_11,
                    json={
                        "version": version,
                        "questions": [
                            {
                                "question_number": 1,
                                "section_id": str(math_11_sec_1),
                                "response_status": "wrong",
                                "reason": "forgotten",
                                "solution_understanding": "self_understood",
                            },
                            {
                                "question_number": 2,
                                "section_id": str(math_11_sec_1),
                                "response_status": "wrong",
                                "reason": "poor_time_management",
                                "solution_understanding": "understood_with_solution",
                            },
                            {
                                "question_number": 3,
                                "section_id": str(math_11_sec_1),
                                "response_status": "unanswered",
                                "reason": "not_studied",
                                "solution_understanding": "still_not_understood",
                            },
                            {
                                "question_number": 4,
                                "section_id": str(math_11_sec_1),
                                "response_status": "correct_uncertain",
                                "reason": "hesitation_between_options",
                                "solution_understanding": "self_understood",
                            },
                        ],
                    },
                )
                assert upsert_q_math_1.status_code == 200
                version = upsert_q_math_1.json()["data"]["version"]

                # Upsert Physics and then test DELETE subject + re-upsert
                upsert_phys_1 = await client.put(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{physics_subject_id}",
                    headers=headers_11,
                    json={
                        "correct": 8,
                        "wrong": 1,
                        "unanswered": 1,
                        "uncertain_correct": 0,
                        "version": version,
                    },
                )
                assert upsert_phys_1.status_code == 200
                version = upsert_phys_1.json()["data"]["version"]

                del_subj = await client.delete(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{physics_subject_id}",
                    headers=headers_11,
                    params={"version": version},
                )
                assert del_subj.status_code == 200
                version += 1

                # Re-add Physics with clean questions for comparison later
                upsert_phys_1 = await client.put(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{physics_subject_id}",
                    headers=headers_11,
                    json={
                        "correct": 9,
                        "wrong": 1,
                        "unanswered": 0,
                        "uncertain_correct": 0,
                        "version": version,
                    },
                )
                assert upsert_phys_1.status_code == 200
                version = upsert_phys_1.json()["data"]["version"]

                upsert_q_phys_1 = await client.put(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{physics_subject_id}/questions",
                    headers=headers_11,
                    json={
                        "version": version,
                        "questions": [
                            {
                                "question_number": 1,
                                "section_id": str(physics_11_sec_1),
                                "response_status": "wrong",
                                "reason": "solving_or_calculation_error",
                                "solution_understanding": "self_understood",
                            }
                        ],
                    },
                )
                assert upsert_q_phys_1.status_code == 200
                version = upsert_q_phys_1.json()["data"]["version"]

                # Complete Exam 1
                complete_1 = await client.post(
                    f"/v1/exam-analyses/{analysis_1_id}/complete",
                    headers=headers_11,
                    json={"version": version},
                )
                assert complete_1.status_code == 200
                assert complete_1.json()["data"]["status"] == "completed"

                # Cannot retake completed scheduled exam -> 409
                retake = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    json={"scheduled_exam_id": g11_exam_1_id},
                )
                assert retake.status_code == 409

                # Verify Outbox event has sections/section_id
                async with session_maker() as session:
                    outbox_rows = (
                        await session.scalars(
                            sa.select(OutboxEvent).where(
                                OutboxEvent.event_type
                                == event_type_for(exam_domain.ExamAnalysisCompleted)
                            )
                        )
                    ).all()
                    assert len(outbox_rows) == 1
                    _, _, payload_data = deserialize_envelope(outbox_rows[0].payload)
                    assert payload_data["exam_analysis_id"] == analysis_1_id
                    assert "sections" in payload_data["subjects"][0]
                    assert payload_data["subjects"][0]["sections"][0][
                        "section_id"
                    ] == str(math_11_sec_1)

                # -----------------------------------------------------------
                # 5. Report, Subject Detail, Counselor Access & Unread Status
                # -----------------------------------------------------------
                # Counselor sees unread status True before reading
                unread_before = await client.post(
                    "/v1/exam-analyses/students/unread-status/query",
                    headers=counselor_headers,
                    json={"student_ids": [str(student_11)]},
                )
                assert unread_before.status_code == 200
                assert (
                    unread_before.json()["data"]["items"][0]["has_unread_exam_analysis"]
                    is True
                )

                # Unassigned counselor forbidden
                unassigned_read = await client.get(
                    f"/v1/exam-analyses/{analysis_1_id}/report",
                    headers=unassigned_counselor_headers,
                )
                assert unassigned_read.status_code == 403

                # Assigned counselor reads report -> marks as read
                counselor_report = await client.get(
                    f"/v1/exam-analyses/{analysis_1_id}/report",
                    headers=counselor_headers,
                )
                assert counselor_report.status_code == 200
                rep = counselor_report.json()["data"]
                assert rep["scheduled_exam_id"] == g11_exam_1_id
                assert rep["provider"] == "maze"
                assert rep["report_data"]["provider"] == "maze"
                assert (
                    rep["report_data"]["section_distribution"][str(math_11_sec_1)] == 4
                )

                unread_after = await client.post(
                    "/v1/exam-analyses/students/unread-status/query",
                    headers=counselor_headers,
                    json={"student_ids": [str(student_11)]},
                )
                assert (
                    unread_after.json()["data"]["items"][0]["has_unread_exam_analysis"]
                    is False
                )

                # Subject question detail returns section_id
                subj_detail = await client.get(
                    f"/v1/exam-analyses/{analysis_1_id}/subjects/{math_subject_id}",
                    headers=counselor_headers,
                )
                assert subj_detail.status_code == 200
                assert subj_detail.json()["data"]["questions"][0]["section_id"] == str(
                    math_11_sec_1
                )

                # -----------------------------------------------------------
                # 6. Second Completed Exam (Subset & Comparison) + Grade 12 Flow
                # -----------------------------------------------------------
                draft_2 = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    json={"scheduled_exam_id": g11_exam_2_id},
                )
                assert draft_2.status_code == 201
                analysis_2_id: str = draft_2.json()["data"]["id"]
                v2 = draft_2.json()["data"]["version"]

                r = await client.put(
                    f"/v1/exam-analyses/{analysis_2_id}/subjects/{math_subject_id}",
                    headers=headers_11,
                    json={
                        "correct": 10,
                        "wrong": 0,
                        "unanswered": 0,
                        "uncertain_correct": 0,
                        "version": v2,
                    },
                )
                assert r.status_code == 200
                v2 = r.json()["data"]["version"]

                r = await client.put(
                    f"/v1/exam-analyses/{analysis_2_id}/subjects/{physics_subject_id}",
                    headers=headers_11,
                    json={
                        "correct": 10,
                        "wrong": 0,
                        "unanswered": 0,
                        "uncertain_correct": 0,
                        "version": v2,
                    },
                )
                assert r.status_code == 200
                v2 = r.json()["data"]["version"]

                comp_2 = await client.post(
                    f"/v1/exam-analyses/{analysis_2_id}/complete",
                    headers=headers_11,
                    json={"version": v2},
                )
                assert comp_2.status_code == 200

                # Student list + Counselor list
                own_list = await client.get(
                    "/v1/exam-analyses",
                    headers=headers_11,
                    params={"status": "completed"},
                )
                assert own_list.status_code == 200
                assert [item["id"] for item in own_list.json()["data"]["items"]] == [
                    analysis_2_id,
                    analysis_1_id,
                ]

                counselor_list = await client.get(
                    f"/v1/exam-analyses/students/{student_11}",
                    headers=counselor_headers,
                    params={"read_filter": "read"},
                )
                assert counselor_list.status_code == 200
                assert [
                    item["id"] for item in counselor_list.json()["data"]["items"]
                ] == [analysis_1_id]

                # Compare completed exams
                comparison = await client.post(
                    "/v1/exam-analyses/comparison",
                    headers=headers_11,
                    json={
                        "exam_analysis_ids": [analysis_2_id, analysis_1_id],
                        "subject_ids": [
                            str(math_subject_id),
                            str(physics_subject_id),
                        ],
                    },
                )
                assert comparison.status_code == 200
                comp_data = comparison.json()["data"]
                assert [e["exam_analysis_id"] for e in comp_data["exams"]] == [
                    analysis_1_id,
                    analysis_2_id,
                ]
                assert comp_data["exams"][0]["provider"] == "maze"
                assert len(comp_data["series"]) == 2

                # Grade 12 student completes subset (only Math SUBJECT spanning G10+G11+G12 sections)
                draft_12 = await client.post(
                    "/v1/exam-analyses",
                    headers=headers_12,
                    json={"scheduled_exam_id": g12_exam_id},
                )
                assert draft_12.status_code == 201
                analysis_12_id: str = draft_12.json()["data"]["id"]
                v12 = draft_12.json()["data"]["version"]

                r12 = await client.put(
                    f"/v1/exam-analyses/{analysis_12_id}/subjects/{math_subject_id}",
                    headers=headers_12,
                    json={
                        "correct": 37,
                        "wrong": 3,
                        "unanswered": 0,
                        "uncertain_correct": 0,
                        "version": v12,
                    },
                )
                assert r12.status_code == 200
                assert r12.json()["data"]["subjects"][0]["total_questions"] == 40
                v12 = r12.json()["data"]["version"]

                q12 = await client.put(
                    f"/v1/exam-analyses/{analysis_12_id}/subjects/{math_subject_id}/questions",
                    headers=headers_12,
                    json={
                        "version": v12,
                        "questions": [
                            {
                                "question_number": 1,
                                "section_id": str(math_10_sec_1),
                                "response_status": "wrong",
                                "reason": "forgotten",
                                "solution_understanding": "self_understood",
                            },
                            {
                                "question_number": 15,
                                "section_id": str(math_11_sec_1),
                                "response_status": "wrong",
                                "reason": "poor_time_management",
                                "solution_understanding": "understood_with_solution",
                            },
                            {
                                "question_number": 39,
                                "section_id": str(calc_12_sec_1),
                                "response_status": "wrong",
                                "reason": "solving_or_calculation_error",
                                "solution_understanding": "still_not_understood",
                            },
                        ],
                    },
                )
                assert q12.status_code == 200
                v12 = q12.json()["data"]["version"]

                comp_12 = await client.post(
                    f"/v1/exam-analyses/{analysis_12_id}/complete",
                    headers=headers_12,
                    json={"version": v12},
                )
                assert comp_12.status_code == 200
                assert comp_12.json()["data"]["status"] == "completed"

                # -----------------------------------------------------------
                # 7. Atomic Season Activation Switches Student Dropdown
                # -----------------------------------------------------------
                create_summer_exam = await client.post(
                    "/v1/exam-analyses/admin/scheduled-exams",
                    headers=admin_headers,
                    json={
                        "provider": "maze",
                        "curriculum_id": str(curriculum_11_math),
                        "exam_season_id": summer_season_id,
                        "exam_date": summer_exam_date.isoformat(),
                        "subjects": [
                            {
                                "subject_id": str(math_subject_id),
                                "total_questions": 10,
                                "display_order": 0,
                                "section_ids": [str(math_11_sec_1)],
                            }
                        ],
                    },
                )
                assert create_summer_exam.status_code == 201
                summer_exam_id: str = create_summer_exam.json()["data"]["id"]

                # Activate summer season -> atomically deactivates academic year
                activate_summer = await client.post(
                    f"/v1/exam-analyses/admin/exam-seasons/{summer_season_id}/activate",
                    headers=admin_headers,
                )
                assert activate_summer.status_code == 200
                assert activate_summer.json()["data"]["is_active"] is True

                seasons_after = await client.get(
                    "/v1/exam-analyses/admin/exam-seasons",
                    headers=admin_headers,
                )
                active_ids = [
                    item["id"]
                    for item in seasons_after.json()["data"]["items"]
                    if item["is_active"]
                ]
                assert active_ids == [summer_season_id]

                # Student dropdown now shows ONLY the newly active summer season exam
                summer_dropdown = await client.get(
                    "/v1/exam-analyses/scheduled-exams",
                    headers=headers_11,
                    params={"provider": "maze"},
                )
                assert summer_dropdown.status_code == 200
                assert [
                    item["id"] for item in summer_dropdown.json()["data"]["items"]
                ] == [summer_exam_id]
        finally:
            app.dependency_overrides.clear()

    asyncio.run(scenario())
