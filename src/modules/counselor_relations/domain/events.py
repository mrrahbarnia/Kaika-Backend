from dataclasses import dataclass
from uuid import UUID

from src.shared.const import DomainEvent

from .types import CounselorId, InvitationId, StudentId


@dataclass(frozen=True, kw_only=True)
class StudentInvitedCounselor(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId


@dataclass(frozen=True, kw_only=True)
class StudentInvitationAccepted(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId


@dataclass(frozen=True, kw_only=True)
class StudentInvitationRejected(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId


@dataclass(frozen=True, kw_only=True)
class StudentInvitationCancelled(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId


@dataclass(frozen=True, kw_only=True)
class CounselorRelationDisconnected(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId
    disconnected_by: UUID
