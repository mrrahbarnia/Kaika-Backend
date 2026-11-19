"""Shared helpers and database fixtures for Insight E2E tests."""

import asyncio
import json
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from uuid import uuid4

import sqlalchemy as sa
from alembic.config import Config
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
from src.modules.identity import domain as identity_domain
from src.modules.identity.infra import PostgresActiveStudentProfileLookup
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.insight import application, domain
from src.modules.insight.infra import PostgresInsightRepository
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
        courses: list[application.SynthesizedCourseOverview] = []
        with suppress(Exception):
            data: dict[str, Any] = json.loads(user_prompt)
            for c in data.get("courses", []):
                course_id = str(c.get("course_id", ""))
                courses.append(
                    application.SynthesizedCourseOverview(
                        course_id=course_id,
                        overview_narrative=f"روایت اجمالی درس {course_id}",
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
            courses=courses,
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
