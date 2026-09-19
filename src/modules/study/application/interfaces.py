from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class StudyBlockSessionLookup(Protocol):
    async def get_completed_seconds(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        plan_block_id: UUID,
    ) -> int: ...
