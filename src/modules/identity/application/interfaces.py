from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class StudentEligibilityLookup(Protocol):
    async def is_active_student(self, session: AsyncSession, user_id: UUID) -> bool: ...
