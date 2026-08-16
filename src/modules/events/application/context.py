from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@dataclass(frozen=True, slots=True, kw_only=True)
class EventHandlerContext:
    session_maker: async_sessionmaker[AsyncSession]
