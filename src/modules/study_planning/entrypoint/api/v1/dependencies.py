from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity.application import StudentCurriculumLookup
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_student_curriculum_lookup,
)
from src.modules.learning_directory.application import (
    CatalogItemLookup,
    CurriculumLookup,
    DirectoryReferenceLookup,
)
from src.modules.learning_directory.entrypoint.api.v1.dependencies import (
    get_catalog_item_lookup,
    get_curriculum_lookup,
    get_directory_reference_lookup,
)
from src.modules.study.application import StudyBlockSessionLookup
from src.modules.study.infra import PostgresStudyBlockSessionLookup
from src.shared.entrypoint.dependencies import get_session_maker

from ....application import (
    PlannedStudyBlockLookup,
    StudyPlanningBlockLookupService,
    StudyPlanQueryService,
    StudyPlanReportService,
    StudyPlanService,
)
from ....application.favorite_services import FavoriteStudyPlanService
from ....infra import FavoriteStudyPlanRepo, StudyPlanRepo, StudyPlanReportRepo


def get_repo() -> StudyPlanRepo:
    return StudyPlanRepo()


def get_favorite_repo() -> FavoriteStudyPlanRepo:
    return FavoriteStudyPlanRepo()


def get_report_repo() -> StudyPlanReportRepo:
    return StudyPlanReportRepo()


def get_counselor_assignment_lookup() -> CounselorAssignmentLookup:
    return PostgresCounselorAssignmentLookup()


def get_study_block_session_lookup() -> StudyBlockSessionLookup:
    return PostgresStudyBlockSessionLookup()


def get_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[StudyPlanRepo, Depends(get_repo)],
    counselor_lookup: Annotated[
        CounselorAssignmentLookup, Depends(get_counselor_assignment_lookup)
    ],
    catalog_lookup: Annotated[CatalogItemLookup, Depends(get_catalog_item_lookup)],
    reference_lookup: Annotated[
        DirectoryReferenceLookup, Depends(get_directory_reference_lookup)
    ],
    curriculum_lookup: Annotated[CurriculumLookup, Depends(get_curriculum_lookup)],
    student_curriculum_lookup: Annotated[
        StudentCurriculumLookup, Depends(get_student_curriculum_lookup)
    ],
) -> StudyPlanService:
    return StudyPlanService(
        repo=repo,
        counselor_lookup=counselor_lookup,
        catalog_lookup=catalog_lookup,
        reference_lookup=reference_lookup,
        curriculum_lookup=curriculum_lookup,
        student_curriculum_lookup=student_curriculum_lookup,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )


def get_favorite_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[FavoriteStudyPlanRepo, Depends(get_favorite_repo)],
    catalog_lookup: Annotated[CatalogItemLookup, Depends(get_catalog_item_lookup)],
    reference_lookup: Annotated[
        DirectoryReferenceLookup, Depends(get_directory_reference_lookup)
    ],
) -> FavoriteStudyPlanService:
    return FavoriteStudyPlanService(
        repo=repo,
        session_maker=session_maker,
        catalog_lookup=catalog_lookup,
        reference_lookup=reference_lookup,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        max_favorite_plans=ENVS.STUDY_PLANNING.MAX_FAVORITE_PLANS,
    )


def get_report_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[StudyPlanReportRepo, Depends(get_report_repo)],
    study_lookup: Annotated[
        StudyBlockSessionLookup, Depends(get_study_block_session_lookup)
    ],
) -> StudyPlanReportService:
    return StudyPlanReportService(
        repo=repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        study_lookup=study_lookup,
    )


def get_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[StudyPlanRepo, Depends(get_repo)],
    counselor_lookup: Annotated[
        CounselorAssignmentLookup, Depends(get_counselor_assignment_lookup)
    ],
) -> StudyPlanQueryService:
    return StudyPlanQueryService(
        repo=repo,
        counselor_lookup=counselor_lookup,
        session_maker=session_maker,
        future_plan_days=ENVS.STUDY_PLANNING.FUTURE_PLAN_DAYS,
    )


def get_planned_study_block_lookup(
    repo: Annotated[StudyPlanRepo, Depends(get_repo)],
) -> PlannedStudyBlockLookup:
    return StudyPlanningBlockLookupService(repo)
