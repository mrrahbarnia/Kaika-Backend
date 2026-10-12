from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from .... import domain


class InviteCounselorIn(BaseModel):
    counselor_user_id: domain.CounselorId


class InvitationOut(BaseModel):
    invitation_id: domain.InvitationId
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    status: domain.InvitationStatus
    created_at: datetime
    decided_at: datetime | None


class InvitationPageOut(BaseModel):
    items: tuple[InvitationOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque cursor for the next page; null when this is the last page."
        ),
    ]


class ReceivedInvitationOut(InvitationOut):
    full_name: str
    curriculum_id: Annotated[
        domain.CurriculumId,
        Field(description="Current projected curriculum ID for the student."),
    ]


class ReceivedInvitationPageOut(BaseModel):
    items: tuple[ReceivedInvitationOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque cursor for the next page; null when this is the last page."
        ),
    ]


class AssignmentOut(BaseModel):
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    full_name: str
    curriculum_id: Annotated[
        domain.CurriculumId,
        Field(
            description=(
                "Current projected curriculum ID; resolve its grade and track through "
                "the Learning Directory academic structure."
            )
        ),
    ]
    assigned_at: datetime


class AssignmentPageOut(BaseModel):
    items: tuple[AssignmentOut, ...]
    total_count: Annotated[
        int,
        Field(
            ge=0,
            description=(
                "Total assigned students matching the filters before pagination."
            ),
        ),
    ]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque cursor for the next page; null when this is the last page."
        ),
    ]


class StudentCounselorOut(BaseModel):
    has_counselor: bool
    counselor_id: domain.CounselorId | None = None
    assigned_at: datetime | None = None
