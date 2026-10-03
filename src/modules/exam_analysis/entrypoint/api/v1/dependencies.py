from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity.application import StudentCurriculumLookup
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_student_curriculum_lookup,
)
from src.modules.learning_directory.application import CurriculumLookup
from src.modules.learning_directory.entrypoint.api.v1.dependencies import (
    get_curriculum_lookup,
)
from src.shared.entrypoint.dependencies import get_session_maker

from .... import application, domain
from ....infra import ExamAnalysisRepo


def get_exam_analysis_repo() -> ExamAnalysisRepo:
    return ExamAnalysisRepo()


def get_scoring_policy() -> domain.ExamScoringPolicy:
    return domain.NegativeMarkingScoringPolicy()


def get_counselor_assignment_lookup() -> CounselorAssignmentLookup:
    return PostgresCounselorAssignmentLookup()


def get_exam_analysis_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[ExamAnalysisRepo, Depends(get_exam_analysis_repo)],
    scoring_policy: Annotated[domain.ExamScoringPolicy, Depends(get_scoring_policy)],
    curriculum_lookup: Annotated[CurriculumLookup, Depends(get_curriculum_lookup)],
    student_curriculum_lookup: Annotated[
        StudentCurriculumLookup, Depends(get_student_curriculum_lookup)
    ],
) -> application.ExamAnalysisService:
    return application.ExamAnalysisService(
        session_maker=session_maker,
        repo=repo,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        scoring_policy=scoring_policy,
        curriculum_lookup=curriculum_lookup,
        student_curriculum_lookup=student_curriculum_lookup,
    )


def get_exam_analysis_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[ExamAnalysisRepo, Depends(get_exam_analysis_repo)],
    counselor_lookup: Annotated[
        CounselorAssignmentLookup, Depends(get_counselor_assignment_lookup)
    ],
) -> application.ExamAnalysisQueryService:
    return application.ExamAnalysisQueryService(
        session_maker=session_maker,
        repo=repo,
        counselor_lookup=counselor_lookup,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )
