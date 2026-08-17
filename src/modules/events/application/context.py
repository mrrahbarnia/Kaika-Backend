from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@dataclass(frozen=True, slots=True, kw_only=True)
class EventHandlerContext:
    session_maker: async_sessionmaker[AsyncSession]
    redis_client: Redis
