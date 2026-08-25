from datetime import datetime

from pydantic import BaseModel

from .... import domain


class InviteStudentIn(BaseModel):
    student_user_id: domain.StudentId


class InvitationOut(BaseModel):
    invitation_id: domain.InvitationId
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    status: domain.InvitationStatus
    created_at: datetime
    decided_at: datetime | None


class InvitationPageOut(BaseModel):
    items: tuple[InvitationOut, ...]
    next_cursor: str | None


class AssignmentOut(BaseModel):
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    assigned_at: datetime


class AssignmentPageOut(BaseModel):
    items: tuple[AssignmentOut, ...]
    next_cursor: str | None
