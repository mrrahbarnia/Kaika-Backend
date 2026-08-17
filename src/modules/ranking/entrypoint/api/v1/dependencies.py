from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.entrypoint.dependencies import get_session_maker

from ....application import RankingQueryService
from ....infra import PostgresRankingRepository


def get_ranking_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
) -> RankingQueryService:
    return RankingQueryService(
        repo=PostgresRankingRepository(), session_maker=session_maker
    )
