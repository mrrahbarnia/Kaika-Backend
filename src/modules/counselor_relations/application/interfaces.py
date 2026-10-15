from datetime import datetime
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

    async def get_assigned_at(
        self,
        session: AsyncSession,
        *,
        counselor_id: UUID,
        student_id: UUID,
    ) -> datetime | None: ...

    async def assigned_student_ids(
        self,
        session: AsyncSession,
        *,
        counselor_id: UUID,
        student_ids: tuple[UUID, ...],
    ) -> frozenset[UUID]: ...

    async def assigned_student_assignments(
        self,
        session: AsyncSession,
        *,
        counselor_id: UUID,
        student_ids: tuple[UUID, ...],
    ) -> dict[UUID, datetime]: ...

    async def find_counselor_for_student(
        self,
        session: AsyncSession,
        *,
        student_id: UUID,
    ) -> UUID | None: ...
