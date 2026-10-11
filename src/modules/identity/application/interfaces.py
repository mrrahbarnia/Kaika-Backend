from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain


class NotificationRecipient(Protocol):
    @property
    def user_id(self) -> domain.UserId: ...

    @property
    def role(self) -> domain.PlatformRole: ...

    @property
    def phone_number(self) -> str: ...

    @property
    def activated_at(self) -> datetime: ...


class ActiveStudentProfile(Protocol):
    @property
    def user_id(self) -> domain.UserId: ...

    @property
    def first_name(self) -> str: ...

    @property
    def last_name(self) -> str: ...

    @property
    def curriculum_id(self) -> domain.CurriculumId: ...

    @property
    def updated_at(self) -> datetime: ...


class ActiveStudentProfileLookup(Protocol):
    async def get_active_student_profile(
        self, session: AsyncSession, user_id: UUID
    ) -> ActiveStudentProfile | None: ...


class CounselorInvitationRecipientLookup(Protocol):
    async def is_eligible_recipient(
        self, session: AsyncSession, user_id: UUID
    ) -> bool: ...


class StudentCurriculumLookup(Protocol):
    async def get_active_student_curriculum_id(
        self, session: AsyncSession, user_id: UUID
    ) -> UUID | None: ...


class NotificationRecipientDirectory(Protocol):
    async def get_active_recipient(
        self, session: AsyncSession, user_id: UUID
    ) -> NotificationRecipient | None: ...

    async def list_active_recipients(
        self,
        session: AsyncSession,
        *,
        activated_on_or_before: datetime,
        cursor: UUID | None,
        limit: int,
    ) -> tuple[NotificationRecipient, ...]: ...
