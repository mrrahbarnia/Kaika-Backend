"""Shared helpers and database fixtures for Insight E2E tests."""

import asyncio
import json
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from alembic import command
from src.core.config import ENVS
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.exam_analysis.infra import PostgresScheduledExamScheduleLookup
from src.modules.identity import domain as identity_domain
from src.modules.identity.infra import PostgresActiveStudentProfileLookup
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.insight import application, domain
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import (
    InsightGenerationRunModel,
    InsightReportExamModel,
    InsightReportModel,
    StudentPatternModel,
    StudentPrescriptionModel,
)
from src.modules.learning_directory import domain as directory_domain
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import (
    CurriculumLookupService,
    LearningDirectoryRepository,
    PostgresCatalogItemLookup,
    get_bundled_directory_manifests,
)
from src.modules.learning_directory.infra.db_models import CatalogItemModel


@dataclass(frozen=True)
class ContainerEndpoints:
    postgres_host: str
    postgres_port: int
    postgres_user: str
    postgres_password: str
    postgres_database: str
    redis_host: str
    redis_port: int


DIRECTORY_MANIFESTS = get_bundled_directory_manifests()

_migrated: bool = False
_directory_seeded: bool = False


def configure_environment(endpoints: ContainerEndpoints) -> None:
    global _migrated
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port

    if not _migrated:

        async def _init_extensions() -> None:
            temp_engine = create_async_engine(ENVS.POSTGRESQL.get_url)
            async with temp_engine.begin() as conn:
                await conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
            await temp_engine.dispose()

        asyncio.run(_init_extensions())

        config = Config("alembic.ini")
        command.upgrade(config, "head")
        # command.check(config)
        _migrated = True


def create_session_maker() -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def ensure_directory_seeded(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    global _directory_seeded
    if _directory_seeded:
        return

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
    _directory_seeded = True


def get_official_curriculum_and_subjects() -> tuple[
    directory_domain.CurriculumId,
    domain.CatalogId,
    domain.CatalogId,
]:
    grade_twelve = next(
        g for g in DIRECTORY_MANIFESTS.academic.grades if g.ordinal == 12
    )
    experimental_track = next(
        t
        for t in DIRECTORY_MANIFESTS.academic.tracks
        if t.code is directory_domain.AcademicTrackCode.EXPERIMENTAL_SCIENCES
    )
    curriculum_id = next(
        c.curriculum_id
        for c in DIRECTORY_MANIFESTS.academic.curricula
        if c.grade_id == grade_twelve.grade_id
        and c.track_id == experimental_track.track_id
    )

    math_item = next(
        item
        for item in DIRECTORY_MANIFESTS.catalog
        if item.item_type is directory_domain.CatalogItemType.SUBJECT
        and "ریاضی" in item.name
    )
    physics_item = next(
        item
        for item in DIRECTORY_MANIFESTS.catalog
        if item.item_type is directory_domain.CatalogItemType.SUBJECT
        and "فیزیک" in item.name
    )
    return (
        curriculum_id,
        domain.CatalogId(math_item.item_id),
        domain.CatalogId(physics_item.item_id),
    )


def get_official_chemistry_catalog_id() -> domain.CatalogId:
    return domain.CatalogId(uuid4())


async def seed_student_account_and_profile(
    session: AsyncSession,
    *,
    student_id: domain.UserId,
    curriculum_id: directory_domain.CurriculumId,
    first_name: str,
    last_name: str,
    phone_number: str,
    at: datetime,
) -> None:
    account_values: dict[Any, Any] = {
        AccountModel.id: student_id,
        AccountModel.phone_number: phone_number,
        AccountModel.hashed_password: "real-hashed-pwd",
        AccountModel.pending_password_hash: None,
        AccountModel.role: identity_domain.PlatformRole.USER,
        AccountModel.status: identity_domain.AccountStatus.ACTIVE,
        AccountModel.created_at: at,
        AccountModel.updated_at: at,
        AccountModel.activated_at: at,
    }
    await session.execute(sa.insert(AccountModel).values(account_values))

    profile_values: dict[Any, Any] = {
        ProfileModel.user_id: student_id,
        ProfileModel.first_name: first_name,
        ProfileModel.last_name: last_name,
        ProfileModel.avatar: "avatar.png",
        ProfileModel.curriculum_id: identity_domain.CurriculumId(curriculum_id),
        ProfileModel.invitation_code: f"INV_{uuid4().hex[:6].upper()}",
        ProfileModel.invited_by_user_id: None,
    }
    await session.execute(sa.insert(ProfileModel).values(profile_values))


class MockNarrativeSynthesizer:
    """Offline mock narrative synthesizer that generates structured report narratives without LLM calls."""

    async def synthesize(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> application.SynthesizedReportPayload:
        sections: list[application.SynthesizedSectionNarrative] = []
        subjects: list[application.SynthesizedSubjectOverview] = []
        with suppress(Exception):
            data: dict[str, Any] = json.loads(user_prompt)
            for sg in data.get("subjects", []):
                subject_id = str(sg.get("subject_id", ""))
                subjects.append(
                    application.SynthesizedSubjectOverview(
                        subject_id=subject_id,
                        overview_narrative=f"روایت اجمالی درس {subject_id}",
                    )
                )
            for s in data.get("sections", []):
                sec_id = str(s.get("section_id", ""))
                sections.append(
                    application.SynthesizedSectionNarrative(
                        section_id=sec_id,
                        narrative=f"روایت تشخیصی موک برای {sec_id}",
                    )
                )
        return application.SynthesizedReportPayload(
            general_narrative="روایت کلی عملکرد دوهفته‌ای موک",
            subjects=subjects,
            sections=sections,
        )


def make_worker_service(
    session_maker: async_sessionmaker[AsyncSession],
    repo: PostgresInsightRepository,
    clock: datetime,
    synthesizer: application.NarrativeSynthesizer | None = None,
) -> application.InsightWorkerService:
    return application.InsightWorkerService(
        repo=repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        counselor_lookup=PostgresCounselorAssignmentLookup(),
        synthesizer=synthesizer if synthesizer is not None else cast(Any, None),
        student_lookup=PostgresActiveStudentProfileLookup(),
        catalog_lookup=PostgresCatalogItemLookup(),
        curriculum_lookup=CurriculumLookupService(),
        schedule_lookup=PostgresScheduledExamScheduleLookup(),
        clock=lambda: clock,
    )


def make_scheduler_service(
    session_maker: async_sessionmaker[AsyncSession],
    repo: PostgresInsightRepository,
    clock: datetime,
) -> application.InsightSchedulerService:
    return application.InsightSchedulerService(
        repo=repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        clock=lambda: clock,
    )


def make_empty_report_content(*, has_habit: bool = True) -> domain.ReportContentDict:
    return {
        "general_narrative": "",
        "summary": {
            "total_superpowers": 0,
            "total_bottlenecks": 0,
            "has_habit_telemetry": has_habit,
        },
        "sections": [],
    }


async def seed_counselor_assignment(
    session: AsyncSession,
    *,
    counselor_id: domain.UserId,
    student_id: domain.UserId,
    assigned_at: datetime,
) -> None:
    from src.modules.counselor_relations.infra.db_models import StudentRelationModel

    await session.execute(
        sa.insert(StudentRelationModel).values(
            {
                StudentRelationModel.student_id: student_id,
                StudentRelationModel.assigned_counselor_id: counselor_id,
                StudentRelationModel.assigned_at: assigned_at,
                StudentRelationModel.created_at: assigned_at,
                StudentRelationModel.updated_at: assigned_at,
            }
        )
    )


def make_api_service(
    session_maker: async_sessionmaker[AsyncSession],
    repo: PostgresInsightRepository,
    clock: datetime,
) -> application.InsightApiService:
    return application.InsightApiService(
        repo=repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        counselor_lookup=PostgresCounselorAssignmentLookup(),
        clock=lambda: clock,
    )


async def seed_biology_subject(
    session: AsyncSession,
    *,
    at: datetime,
) -> domain.CatalogId:
    biology_id = directory_domain.CatalogItemId(uuid4())
    values: dict[Any, Any] = {
        CatalogItemModel.id: biology_id,
        CatalogItemModel.parent_id: None,
        CatalogItemModel.name: "زیست‌شناسی",
        CatalogItemModel.item_type: directory_domain.CatalogItemType.SUBJECT,
        CatalogItemModel.is_active: True,
        CatalogItemModel.created_at: at,
        CatalogItemModel.updated_at: at,
        CatalogItemModel.deleted_at: None,
    }
    await session.execute(sa.insert(CatalogItemModel).values(values))
    return domain.CatalogId(biology_id)


async def seed_insight_report(
    session: AsyncSession,
    *,
    id: domain.InsightReportId,
    student_id: domain.UserId,
    period_start_date: date,
    period_end_date: date,
    status: domain.InsightReportStatus,
    report_content: domain.ReportContentDict,
    has_habit_telemetry: bool,
    exam_analysis_ids: tuple[domain.ExamAnalysisId, ...],
    generation_run_id: domain.GenerationRunId | None = None,
    reviewed_by_user_id: domain.UserId | None = None,
    counselor_reviewed_at: datetime | None = None,
    published_at: datetime | None = None,
) -> None:
    resolved_run_id = generation_run_id
    if resolved_run_id is None:
        run_end = max(period_end_date, period_start_date + timedelta(days=2))
        existing_run_id = await session.scalar(
            sa.select(InsightGenerationRunModel.id)
            .where(
                InsightGenerationRunModel.period_start_date == period_start_date,
                InsightGenerationRunModel.period_end_date == run_end,
            )
            .limit(1)
        )
        if existing_run_id is not None:
            resolved_run_id = existing_run_id
        else:
            overlapping_id = await session.scalar(
                sa.select(InsightGenerationRunModel.id)
                .where(
                    InsightGenerationRunModel.status
                    != domain.GenerationRunStatus.FAILED,
                    sa.func.daterange(
                        InsightGenerationRunModel.period_start_date,
                        InsightGenerationRunModel.period_end_date,
                        "[]",
                    ).op("&&")(sa.func.daterange(period_start_date, run_end, "[]")),
                )
                .limit(1)
            )
            resolved_run_id = domain.GenerationRunId(uuid4())
            seed_run_status = (
                domain.GenerationRunStatus.FAILED
                if overlapping_id is not None
                else domain.GenerationRunStatus.COMPLETED
            )
            run_values: dict[Any, Any] = {
                InsightGenerationRunModel.id: resolved_run_id,
                InsightGenerationRunModel.period_start_date: period_start_date,
                InsightGenerationRunModel.period_end_date: run_end,
                InsightGenerationRunModel.requested_by_user_id: domain.UserId(uuid4()),
                InsightGenerationRunModel.status: seed_run_status,
                InsightGenerationRunModel.reports_created_count: 1,
                InsightGenerationRunModel.nudges_emitted_count: 0,
            }
            await session.execute(sa.insert(InsightGenerationRunModel).values(run_values))

    report_values: dict[Any, Any] = {
        InsightReportModel.id: id,
        InsightReportModel.generation_run_id: resolved_run_id,
        InsightReportModel.student_id: student_id,
        InsightReportModel.period_start_date: period_start_date,
        InsightReportModel.period_end_date: period_end_date,
        InsightReportModel.status: status,
        InsightReportModel.report_content: report_content,
        InsightReportModel.has_habit_telemetry: has_habit_telemetry,
        InsightReportModel.reviewed_by_user_id: reviewed_by_user_id,
        InsightReportModel.counselor_reviewed_at: counselor_reviewed_at,
        InsightReportModel.published_at: published_at,
    }
    await session.execute(pg_insert(InsightReportModel).values(report_values))

    if exam_analysis_ids:
        exam_rows: list[dict[Any, Any]] = [
            {
                InsightReportExamModel.report_id: id,
                InsightReportExamModel.exam_analysis_id: exam_id,
            }
            for exam_id in exam_analysis_ids
        ]
        await session.execute(pg_insert(InsightReportExamModel).values(exam_rows))


async def seed_student_pattern(
    session: AsyncSession,
    *,
    id: domain.PatternTrackerId,
    student_id: domain.UserId,
    pattern_type: domain.PatternType,
    catalog_id: domain.CatalogId,
    status: domain.PatternStatus,
    detected_at: datetime,
    catalog_scope: domain.CatalogScope = domain.CatalogScope.SUBJECT,
    subject_id: domain.CatalogId | None = None,
) -> None:
    pattern_values: dict[Any, Any] = {
        StudentPatternModel.id: id,
        StudentPatternModel.student_id: student_id,
        StudentPatternModel.pattern_type: pattern_type,
        StudentPatternModel.catalog_id: catalog_id,
        StudentPatternModel.catalog_scope: catalog_scope,
        StudentPatternModel.subject_id: subject_id or catalog_id,
        StudentPatternModel.status: status,
        StudentPatternModel.occurrences_count: 1,
        StudentPatternModel.consecutive_clean_count: 0,
        StudentPatternModel.first_detected_at: detected_at,
        StudentPatternModel.last_detected_at: detected_at,
        StudentPatternModel.resolved_at: None,
    }
    stmt = (
        pg_insert(StudentPatternModel)
        .values(pattern_values)
        .on_conflict_do_update(
            constraint="uq_insight_student_patterns_key",
            set_={
                StudentPatternModel.occurrences_count: (
                    StudentPatternModel.occurrences_count + 1
                ),
                StudentPatternModel.consecutive_clean_count: 0,
                StudentPatternModel.status: status,
                StudentPatternModel.last_detected_at: detected_at,
                StudentPatternModel.resolved_at: None,
            },
        )
    )
    await session.execute(stmt)


async def seed_student_prescription(
    session: AsyncSession,
    *,
    id: domain.PrescriptionId,
    pattern_id: domain.PatternTrackerId,
    report_id: domain.InsightReportId,
    prescription_type: domain.PrescriptionType,
    target_minutes: int,
    activation_status: domain.PrescriptionActivationStatus = (
        domain.PrescriptionActivationStatus.ACTIVE
    ),
    baseline_error_count: int = 4,
    baseline_error_rate: float = 0.20,
    prescribed_at: datetime | None = None,
) -> None:
    presc_values: dict[Any, Any] = {
        StudentPrescriptionModel.id: id,
        StudentPrescriptionModel.pattern_id: pattern_id,
        StudentPrescriptionModel.report_id: report_id,
        StudentPrescriptionModel.prescription_type: prescription_type,
        StudentPrescriptionModel.target_minutes: target_minutes,
        StudentPrescriptionModel.current_completed_minutes: 0,
        StudentPrescriptionModel.compliance_status: domain.ComplianceStatus.PENDING,
        StudentPrescriptionModel.outcome_status: domain.OutcomeStatus.PENDING,
        StudentPrescriptionModel.activation_status: activation_status,
        StudentPrescriptionModel.baseline_error_count: baseline_error_count,
        StudentPrescriptionModel.baseline_error_rate: baseline_error_rate,
    }
    if prescribed_at is not None:
        presc_values[StudentPrescriptionModel.prescribed_at] = prescribed_at
    await session.execute(pg_insert(StudentPrescriptionModel).values(presc_values))


async def fetch_prescription_by_id(
    session: AsyncSession,
    *,
    prescription_id: domain.PrescriptionId,
) -> StudentPrescriptionModel | None:
    stmt = sa.select(StudentPrescriptionModel).where(
        StudentPrescriptionModel.id == prescription_id
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def fetch_active_prescriptions(
    session: AsyncSession,
    *,
    student_id: domain.UserId,
) -> list[StudentPrescriptionModel]:
    stmt = (
        sa.select(StudentPrescriptionModel)
        .select_from(StudentPrescriptionModel)
        .join(
            StudentPatternModel,
            StudentPrescriptionModel.pattern_id == StudentPatternModel.id,
        )
        .join(
            InsightReportModel,
            StudentPrescriptionModel.report_id == InsightReportModel.id,
        )
        .where(
            StudentPatternModel.student_id == student_id,
            StudentPrescriptionModel.compliance_status
            == domain.ComplianceStatus.PENDING,
            StudentPatternModel.status != domain.PatternStatus.RESOLVED,
            InsightReportModel.status != domain.InsightReportStatus.REJECTED,
        )
    )
    return list((await session.execute(stmt)).scalars().all())
