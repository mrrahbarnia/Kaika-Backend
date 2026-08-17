from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.shared.entrypoint.dependencies import get_redis_client, get_session_maker

from ....application import CategoryQueryService, CategoryService
from ....infra import PostgresCategoryRepository, RedisCategoryCache


def get_category_repo() -> PostgresCategoryRepository:
    return PostgresCategoryRepository()


def get_category_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[PostgresCategoryRepository, Depends(get_category_repo)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
) -> CategoryService:
    return CategoryService(
        repo=repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        cache=RedisCategoryCache(
            redis=redis_client,
            ttl_seconds=ENVS.TAXONOMY.CACHE_TTL_SECONDS,
        ),
    )


def get_category_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[PostgresCategoryRepository, Depends(get_category_repo)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
) -> CategoryQueryService:
    return CategoryQueryService(
        repo=repo,
        session_maker=session_maker,
        cache=RedisCategoryCache(
            redis=redis_client,
            ttl_seconds=ENVS.TAXONOMY.CACHE_TTL_SECONDS,
        ),
    )
