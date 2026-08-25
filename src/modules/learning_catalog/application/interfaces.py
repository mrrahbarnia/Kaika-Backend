from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class LearningCatalogLookup(Protocol):
    async def is_active(self, session: AsyncSession, item_id: UUID) -> bool: ...
