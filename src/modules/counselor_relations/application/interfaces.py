from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class CounselorAssignmentLookup(Protocol):
    async def is_assigned(
        self,
        session: AsyncSession,
        *,
        counselor_id: UUID,
        student_id: UUID,
    ) -> bool: ...
