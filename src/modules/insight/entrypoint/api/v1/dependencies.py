from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.shared.entrypoint.dependencies import get_session_maker

from .... import application
from ....infra import PostgresInsightRepository


def get_insight_repo() -> PostgresInsightRepository:
    return PostgresInsightRepository()


def get_counselor_assignment_lookup() -> CounselorAssignmentLookup:
    return PostgresCounselorAssignmentLookup()


def get_insight_api_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[PostgresInsightRepository, Depends(get_insight_repo)],
    counselor_lookup: Annotated[
        CounselorAssignmentLookup, Depends(get_counselor_assignment_lookup)
    ],
) -> application.InsightApiService:
    return application.InsightApiService(
        repo=repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        counselor_lookup=counselor_lookup,
    )


def get_insight_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[PostgresInsightRepository, Depends(get_insight_repo)],
    counselor_lookup: Annotated[
        CounselorAssignmentLookup, Depends(get_counselor_assignment_lookup)
    ],
) -> application.InsightQueryService:
    return application.InsightQueryService(
        repo=repo,
        session_maker=session_maker,
        counselor_lookup=counselor_lookup,
    )
