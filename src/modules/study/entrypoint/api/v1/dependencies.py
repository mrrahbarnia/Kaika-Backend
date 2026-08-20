from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.taxonomy.application import CategoryLookup, CategoryQueryService
from src.modules.taxonomy.infra import PostgresCategoryRepository, RedisCategoryCache
from src.shared.entrypoint.dependencies import get_redis_client, get_session_maker

from ....application import RoomService, SessionService, StudyQueryService
from ....infra import (
    StudyReadRepo,
    StudyReflectionRepo,
    StudyRoomRepo,
    StudySessionRepo,
)


def get_room_repo() -> StudyRoomRepo:
    return StudyRoomRepo()


def get_session_repo() -> StudySessionRepo:
    return StudySessionRepo()


def get_read_repo() -> StudyReadRepo:
    return StudyReadRepo()


def get_reflection_repo() -> StudyReflectionRepo:
    return StudyReflectionRepo()


def get_category_lookup(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
) -> CategoryLookup:
    return CategoryQueryService(
        repo=PostgresCategoryRepository(),
        session_maker=session_maker,
        cache=RedisCategoryCache(
            redis=redis_client,
            ttl_seconds=ENVS.TAXONOMY.CACHE_TTL_SECONDS,
        ),
    )


def get_room_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    room_repo: Annotated[StudyRoomRepo, Depends(get_room_repo)],
    category_lookup: Annotated[CategoryLookup, Depends(get_category_lookup)],
) -> RoomService:
    return RoomService(
        room_repo=room_repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        category_lookup=category_lookup,
    )


def get_session_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    room_repo: Annotated[StudyRoomRepo, Depends(get_room_repo)],
    session_repo: Annotated[StudySessionRepo, Depends(get_session_repo)],
    reflection_repo: Annotated[StudyReflectionRepo, Depends(get_reflection_repo)],
) -> SessionService:
    return SessionService(
        room_repo=room_repo,
        session_repo=session_repo,
        reflection_repo=reflection_repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )


def get_study_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    room_repo: Annotated[StudyRoomRepo, Depends(get_room_repo)],
    session_repo: Annotated[StudySessionRepo, Depends(get_session_repo)],
    read_repo: Annotated[StudyReadRepo, Depends(get_read_repo)],
) -> StudyQueryService:
    return StudyQueryService(
        room_repo=room_repo,
        session_repo=session_repo,
        read_repo=read_repo,
        session_maker=session_maker,
    )
