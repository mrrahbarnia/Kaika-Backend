from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity.application import StudentEligibilityLookup
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_student_eligibility_lookup,
)
from src.shared.entrypoint.dependencies import get_session_maker

from ....application import CounselorRelationQueryService, CounselorRelationService
from ....infra import CounselorRelationRepository


def get_repo() -> CounselorRelationRepository:
    return CounselorRelationRepository()


def get_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[CounselorRelationRepository, Depends(get_repo)],
    student_lookup: Annotated[
        StudentEligibilityLookup, Depends(get_student_eligibility_lookup)
    ],
) -> CounselorRelationService:
    return CounselorRelationService(
        repo=repo,
        student_lookup=student_lookup,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )


def get_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[CounselorRelationRepository, Depends(get_repo)],
) -> CounselorRelationQueryService:
    return CounselorRelationQueryService(repo=repo, session_maker=session_maker)
