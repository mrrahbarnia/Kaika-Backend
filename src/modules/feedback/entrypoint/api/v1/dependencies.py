from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.entrypoint.dependencies import get_session_maker

from .... import application
from ....infra import FeedbackRepository


def get_repo() -> FeedbackRepository:
    return FeedbackRepository()


def get_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[FeedbackRepository, Depends(get_repo)],
) -> application.FeedbackService:
    return application.FeedbackService(repo=repo, session_maker=session_maker)


def get_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[FeedbackRepository, Depends(get_repo)],
) -> application.FeedbackQueryService:
    return application.FeedbackQueryService(repo=repo, session_maker=session_maker)
