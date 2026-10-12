import base64
import binascii
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.learning_directory.application import CurriculumLookup

from .. import domain
from ..infra import CounselorRelationRepository
from ..infra.repository import InvitationRecord, ReceivedInvitationRecord
from . import errors
from .models import (
    AssignmentPage,
    AssignmentView,
    CursorPage,
    InvitationView,
    ReceivedInvitationView,
    StudentCounselorView,
)


def _encode_cursor(timestamp: datetime, identifier: UUID) -> str:
    raw = f"{timestamp.isoformat()}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(value: str | None) -> tuple[datetime, UUID] | None:
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        timestamp_value, identifier_value = raw.split("|", maxsplit=1)
        timestamp = datetime.fromisoformat(timestamp_value)
        identifier = UUID(identifier_value)
    except (binascii.Error, ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid pagination cursor") from error
    offset = timestamp.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise ValueError("invalid pagination cursor")
    return timestamp, identifier


class CounselorRelationQueryService:
    def __init__(
        self,
        *,
        repo: CounselorRelationRepository,
        curriculum_lookup: CurriculumLookup,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._curriculum_lookup = curriculum_lookup
        self._session_maker = session_maker

    async def list_sent(
        self,
        student_id: domain.StudentId,
        *,
        status: domain.InvitationStatus | None,
        cursor: str | None,
        limit: int,
    ) -> CursorPage[InvitationView]:
        decoded = _decode_cursor(cursor)
        typed_cursor = (
            (decoded[0], domain.InvitationId(decoded[1]))
            if decoded is not None
            else None
        )
        async with self._session_maker() as session:
            records = await self._repo.list_by_student(
                session,
                student_id=student_id,
                status=status,
                cursor=typed_cursor,
                limit=limit + 1,
            )

        return self._invitation_page(records, limit)

    async def list_received(
        self,
        counselor_id: domain.CounselorId,
        *,
        status: domain.InvitationStatus | None,
        text: str | None,
        cursor: str | None,
        limit: int,
    ) -> CursorPage[ReceivedInvitationView]:
        decoded = _decode_cursor(cursor)
        typed_cursor = (
            (decoded[0], domain.InvitationId(decoded[1]))
            if decoded is not None
            else None
        )
        async with self._session_maker() as session:
            records = await self._repo.list_by_counselor(
                session,
                counselor_id=counselor_id,
                status=status,
                text=text,
                cursor=typed_cursor,
                limit=limit + 1,
            )

        return self._received_invitation_page(records, limit)

    async def list_students(
        self,
        counselor_id: domain.CounselorId,
        *,
        text: str | None,
        grade_ids: frozenset[UUID],
        cursor: str | None,
        limit: int,
    ) -> AssignmentPage:
        decoded = _decode_cursor(cursor)
        typed_cursor = (
            (decoded[0], domain.StudentId(decoded[1])) if decoded is not None else None
        )
        async with self._session_maker() as session:
            resolved_curriculum_ids = (
                await self._curriculum_lookup.curriculum_ids_for_active_grades(
                    session, grade_ids
                )
                if grade_ids
                else None
            )
            if grade_ids and resolved_curriculum_ids is None:
                raise errors.InvalidStudentGradeFilter()

            curriculum_ids = (
                frozenset(
                    domain.CurriculumId(value) for value in resolved_curriculum_ids
                )
                if resolved_curriculum_ids is not None
                else None
            )
            total_count = await self._repo.count_assignments(
                session,
                counselor_id=counselor_id,
                text=text,
                curriculum_ids=curriculum_ids,
            )
            records = await self._repo.list_assignments(
                session,
                counselor_id=counselor_id,
                text=text,
                curriculum_ids=curriculum_ids,
                cursor=typed_cursor,
                limit=limit + 1,
            )
        has_more = len(records) > limit
        visible = records[:limit]
        next_cursor = (
            _encode_cursor(visible[-1].assigned_at, visible[-1].student_id)
            if has_more
            else None
        )
        return AssignmentPage(
            items=tuple(
                AssignmentView(
                    counselor_id=record.counselor_id,
                    student_id=record.student_id,
                    full_name=record.full_name,
                    curriculum_id=record.curriculum_id,
                    assigned_at=record.assigned_at,
                )
                for record in visible
            ),
            next_cursor=next_cursor,
            total_count=total_count,
        )

    @staticmethod
    def _invitation_page(
        records: list[InvitationRecord], limit: int
    ) -> CursorPage[InvitationView]:
        has_more = len(records) > limit
        visible = records[:limit]
        items = tuple(
            InvitationView(
                invitation_id=record.id,
                counselor_id=record.counselor_id,
                student_id=record.student_id,
                status=record.status,
                created_at=record.created_at,
                decided_at=record.decided_at,
            )
            for record in visible
        )
        next_cursor = (
            _encode_cursor(items[-1].created_at, items[-1].invitation_id)
            if has_more
            else None
        )

        return CursorPage(items=items, next_cursor=next_cursor)

    @staticmethod
    def _received_invitation_page(
        records: list[ReceivedInvitationRecord], limit: int
    ) -> CursorPage[ReceivedInvitationView]:
        has_more = len(records) > limit
        visible = records[:limit]
        items = tuple(
            ReceivedInvitationView(
                invitation_id=record.id,
                counselor_id=record.counselor_id,
                student_id=record.student_id,
                status=record.status,
                full_name=record.full_name,
                curriculum_id=record.curriculum_id,
                created_at=record.created_at,
                decided_at=record.decided_at,
            )
            for record in visible
        )
        next_cursor = (
            _encode_cursor(items[-1].created_at, items[-1].invitation_id)
            if has_more
            else None
        )
        return CursorPage(items=items, next_cursor=next_cursor)

    async def get_student_counselor(
        self,
        student_id: domain.StudentId,
    ) -> StudentCounselorView:
        async with self._session_maker() as session:
            record = await self._repo.find_assignment_by_student(
                session, student_id=student_id
            )
        if record is None:
            return StudentCounselorView(
                has_counselor=False,
                counselor_id=None,
                assigned_at=None,
            )

        return StudentCounselorView(
            has_counselor=True,
            counselor_id=record.counselor_id,
            assigned_at=record.assigned_at,
        )
