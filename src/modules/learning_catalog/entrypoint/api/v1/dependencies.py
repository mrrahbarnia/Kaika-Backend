from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.entrypoint.dependencies import get_session_maker

from ....application import LearningCatalogLookup, LearningCatalogQueryService
from ....infra import LearningCatalogRepository, PostgresLearningCatalogLookup


def get_learning_catalog_repo() -> LearningCatalogRepository:
    return LearningCatalogRepository()


def get_learning_catalog_lookup() -> LearningCatalogLookup:
    return PostgresLearningCatalogLookup()


def get_learning_catalog_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[LearningCatalogRepository, Depends(get_learning_catalog_repo)],
) -> LearningCatalogQueryService:
    return LearningCatalogQueryService(repo=repo, session_maker=session_maker)
