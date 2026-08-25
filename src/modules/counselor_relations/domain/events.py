from dataclasses import dataclass

from src.shared.const import DomainEvent

from .types import CounselorId, InvitationId, StudentId


@dataclass(frozen=True, kw_only=True)
class StudentInvitedByCounselor(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId


@dataclass(frozen=True, kw_only=True)
class CounselorInvitationAccepted(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId


@dataclass(frozen=True, kw_only=True)
class CounselorInvitationRejected(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId


@dataclass(frozen=True, kw_only=True)
class CounselorInvitationCancelled(DomainEvent):
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId
