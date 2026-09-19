from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class PlannedStudyBlockLookup(Protocol):
    async def resolve_catalog_id(
        self,
        session: AsyncSession,
        *,
        block_id: UUID,
        student_id: UUID,
        started_at: datetime,
    ) -> UUID | None: ...
