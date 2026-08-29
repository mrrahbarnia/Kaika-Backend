from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class CatalogItemLookup(Protocol):
    async def is_active(self, session: AsyncSession, item_id: UUID) -> bool: ...

    async def active_ids(
        self, session: AsyncSession, item_ids: frozenset[UUID]
    ) -> frozenset[UUID]: ...
