from dataclasses import dataclass
from datetime import datetime
from typing import Generic, TypeVar

from .. import domain


@dataclass(frozen=True, kw_only=True)
class InviteCounselorCommand:
    counselor_id: domain.CounselorId


@dataclass(frozen=True)
class InvitationView:
    invitation_id: domain.InvitationId
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    status: domain.InvitationStatus
    created_at: datetime
    decided_at: datetime | None


@dataclass(frozen=True)
class ReceivedInvitationView:
    invitation_id: domain.InvitationId
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    status: domain.InvitationStatus
    full_name: str
    curriculum_id: domain.CurriculumId
    created_at: datetime
    decided_at: datetime | None


@dataclass(frozen=True)
class AssignmentView:
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    full_name: str
    curriculum_id: domain.CurriculumId
    assigned_at: datetime


@dataclass(frozen=True)
class AssignmentPage:
    items: tuple[AssignmentView, ...]
    next_cursor: str | None
    total_count: int


@dataclass(frozen=True)
class StudentCounselorView:
    has_counselor: bool
    counselor_id: domain.CounselorId | None = None
    assigned_at: datetime | None = None


T = TypeVar("T")


@dataclass(frozen=True)
class CursorPage(Generic[T]):
    items: tuple[T, ...]
    next_cursor: str | None
