from datetime import date, datetime
from enum import StrEnum, auto
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.core.config import ENVS
from src.shared.utils import StrippedStr

from .... import application, domain


class CreateRoomIn(BaseModel):
    name: Annotated[StrippedStr, Field(max_length=255)]
    image: Annotated[StrippedStr, Field(max_length=255)]
    description: str | None = None
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    capacity: Annotated[int | None, Field(gt=0)] = None


class EditRoomIn(BaseModel):
    name: Annotated[StrippedStr, Field(max_length=255)] | None = None
    image: Annotated[StrippedStr, Field(max_length=255)] | None = None
    description: str | None = None
    visibility: domain.RoomVisibility | None = None
    join_policy: domain.RoomJoinPolicy | None = None
    capacity: Annotated[int | None, Field(gt=0)] = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one room field is required")
        required_values = ("name", "image", "visibility", "join_policy")
        if any(
            field in self.model_fields_set and getattr(self, field) is None
            for field in required_values
        ):
            raise ValueError("name, image, visibility, and join_policy cannot be null")
        return self


class MemberRoleIn(BaseModel):
    role: application.MemberRoleChange


class JoinRequestDecisionIn(BaseModel):
    decision: application.JoinRequestDecision


class CreateRoomOut(BaseModel):
    room_id: domain.RoomId
    invitation_code: Annotated[
        str, Field(description="Code used to find this room through exact discovery.")
    ]


class AdmissionOut(BaseModel):
    status: Annotated[
        application.AdmissionStatus,
        Field(description="Whether admission joined immediately or remains pending."),
    ]
    request_id: Annotated[
        domain.JoinRequestId | None,
        Field(description="Created request ID for pending admission; otherwise null."),
    ] = None


class SessionCreatedOut(BaseModel):
    session_id: domain.SessionId
    mode: domain.StudySessionMode
    planned_duration_minutes: int | None
    started_at: datetime
    stale_at: datetime


class StartSessionIn(BaseModel):
    mode: domain.StudySessionMode
    planned_duration_minutes: Annotated[
        int | None, Field(gt=0, le=ENVS.STUDY.MAX_TIMER_MINUTES)
    ] = None
    catalog_id: domain.CatalogId | None = None
    plan_block_id: domain.PlanBlockId | None = None

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if (self.catalog_id is None) and (self.plan_block_id is None):
            raise ValueError("either catalog_id or plan_block_id is required")

        if (self.catalog_id is not None) and (self.plan_block_id is not None):
            raise ValueError("catalog_id and plan_block_id are mutually exclusive")

        if (
            self.mode is domain.StudySessionMode.TIMER
            and self.planned_duration_minutes is None
        ):
            raise ValueError("timer mode requires planned_duration_minutes")

        if (
            self.mode is domain.StudySessionMode.OPEN_ENDED
            and self.planned_duration_minutes is not None
        ):
            raise ValueError("open-ended mode forbids planned_duration_minutes")

        return self


class SessionCompletedOut(BaseModel):
    session_id: domain.SessionId


class PlannedBlockProgressQueryIn(BaseModel):
    block_ids: Annotated[list[domain.PlanBlockId], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def validate_unique_ids(self) -> Self:
        if len(self.block_ids) != len(set(self.block_ids)):
            raise ValueError("block_ids must be unique")
        return self


class PlannedBlockProgressOut(BaseModel):
    plan_block_id: domain.PlanBlockId
    completed_seconds: Annotated[int, Field(ge=0)]


class PlannedBlockProgressQueryOut(BaseModel):
    items: tuple[PlannedBlockProgressOut, ...]
    calculated_at: Annotated[
        datetime, Field(description="Timezone-aware UTC calculation timestamp.")
    ]


class SubmitSessionReflectionIn(BaseModel):
    lesson_key: domain.LessonKey
    subject_keys: frozenset[domain.SubjectKey]
    custom_lesson: Annotated[StrippedStr, Field(max_length=255)] | None = None


class SessionReflectionCreatedOut(BaseModel):
    reflection_id: domain.ReflectionId
    question_key: Annotated[
        domain.ReflectionQuestionKey,
        Field(
            description="Stable key the frontend uses to render the assigned question."
        ),
    ]


class AnswerSessionReflectionIn(BaseModel):
    answer_key: Annotated[StrippedStr, Field(max_length=100)]


class RoomSummaryOut(BaseModel):
    room_id: domain.RoomId
    name: str
    image: str
    description: str | None
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    capacity: int | None
    created_at: datetime


class RoomNamesQueryIn(BaseModel):
    room_ids: Annotated[list[domain.RoomId], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def validate_unique_ids(self) -> Self:
        if len(self.room_ids) != len(set(self.room_ids)):
            raise ValueError("room_ids must be unique")
        return self


class RoomNameOut(BaseModel):
    room_id: domain.RoomId
    name: str


class RoomNamesQueryOut(BaseModel):
    items: tuple[RoomNameOut, ...]


class _RoomListSummaryBaseOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: domain.RoomId
    name: str
    image: str
    join_policy: domain.RoomJoinPolicy


class NewestRoomSummaryOut(_RoomListSummaryBaseOut):
    caller_status: Annotated[
        application.RoomCallerStatus | None,
        Field(
            default=None,
            exclude_if=lambda value: value is None,
            description=(
                "Authenticated caller's relationship to the room: member, "
                "not_member, or pending. Omitted for anonymous callers."
            ),
        ),
    ]


class MemberCountRoomSummaryOut(NewestRoomSummaryOut):
    capacity: int | None
    member_count: Annotated[int, Field(ge=0)]


class OnlineMemberCountRoomSummaryOut(NewestRoomSummaryOut):
    online_member_count: Annotated[int, Field(ge=0)]


type RoomListItemOut = (
    NewestRoomSummaryOut | MemberCountRoomSummaryOut | OnlineMemberCountRoomSummaryOut
)


class MyNewestRoomSummaryOut(_RoomListSummaryBaseOut):
    visibility: Annotated[
        domain.RoomVisibility,
        Field(description="Whether this room is publicly discoverable."),
    ]


class MyMemberCountRoomSummaryOut(MyNewestRoomSummaryOut):
    capacity: int | None
    member_count: Annotated[int, Field(ge=0)]


class MyOnlineMemberCountRoomSummaryOut(MyNewestRoomSummaryOut):
    online_member_count: Annotated[int, Field(ge=0)]


type MyRoomListItemOut = (
    MyNewestRoomSummaryOut
    | MyMemberCountRoomSummaryOut
    | MyOnlineMemberCountRoomSummaryOut
)


class RoomDetailOut(RoomSummaryOut):
    owner_id: domain.UserId
    status: domain.RoomStatus
    invitation_code: Annotated[
        str | None,
        Field(
            description="Visible only to room moderators and platform administrators."
        ),
    ]


class RoomDetailViewOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: domain.RoomId
    image: str
    name: str
    description: str | None
    join_policy: domain.RoomJoinPolicy
    capacity: int | None
    member_count: Annotated[int, Field(ge=0)]
    invitation_code: str | None
    role: Annotated[
        domain.MembershipRole | None,
        Field(description="The authenticated caller's active membership role."),
    ] = None
    has_pending_join_request: Annotated[
        bool | None,
        Field(
            default=None,
            description=(
                "Whether the authenticated caller has a pending join request; "
                "included only for approval-required rooms."
            ),
        ),
    ]
    pending_join_request_count: Annotated[
        int | None,
        Field(
            default=None,
            ge=0,
            exclude_if=lambda value: value is None,
            description=(
                "Included only for room owners and admins when join approval is "
                "required."
            ),
        ),
    ]


class MembershipOut(BaseModel):
    user_id: domain.UserId
    role: domain.MembershipRole
    joined_at: datetime


class JoinRequestOut(BaseModel):
    request_id: domain.JoinRequestId
    user_id: domain.UserId
    requested_at: datetime


class SessionOut(BaseModel):
    session_id: domain.SessionId
    room_id: domain.RoomId
    user_id: domain.UserId
    status: domain.StudySessionStatus
    started_at: datetime
    mode: domain.StudySessionMode
    planned_duration_minutes: int | None
    stale_at: datetime
    completed_at: datetime | None
    catalog_id: domain.CatalogId | None
    plan_block_id: domain.PlanBlockId | None


class RoomPageOut(BaseModel):
    items: tuple[RoomListItemOut, ...]
    total_count: Annotated[
        int,
        Field(ge=0, description="Total rooms matching the filters before pagination."),
    ]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque sort-specific cursor for the next page; null on the last page."
        ),
    ]


class MyRoomPageOut(BaseModel):
    items: tuple[MyRoomListItemOut, ...]
    total_count: Annotated[
        int,
        Field(ge=0, description="Total rooms matching the filters before pagination."),
    ]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque sort-specific cursor for the next page; null on the last page."
        ),
    ]


class MembershipPageOut(BaseModel):
    items: tuple[MembershipOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque cursor for the next page; null when this is the last page."
        ),
    ]


class JoinRequestPageOut(BaseModel):
    items: tuple[JoinRequestOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque cursor for the next page; null when this is the last page."
        ),
    ]


class LongestActiveSessionOut(BaseModel):
    user_id: domain.UserId
    session_time_min: Annotated[int, Field(ge=0)]


class ActiveRoomSessionSummaryOut(BaseModel):
    active_members: Annotated[int, Field(ge=0)]
    longest_sessions: tuple[LongestActiveSessionOut, ...]


class StudyStatisticsPeriod(StrEnum):
    WEEKLY = auto()
    MONTHLY = auto()


class DailyStudyStatisticOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    date: date
    study_minutes: Annotated[int, Field(ge=0)]


class MonthlyStudyStatisticOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    year: int
    month: Annotated[int, Field(ge=1, le=12)]
    study_minutes: Annotated[int, Field(ge=0)]


class WeeklyStudyStatisticsOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    period: Literal[StudyStatisticsPeriod.WEEKLY] = StudyStatisticsPeriod.WEEKLY
    total_minutes: Annotated[int, Field(ge=0)]
    items: list[DailyStudyStatisticOut]


class MonthlyStudyStatisticsOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    period: Literal[StudyStatisticsPeriod.MONTHLY] = StudyStatisticsPeriod.MONTHLY
    total_minutes: Annotated[int, Field(ge=0)]
    items: list[MonthlyStudyStatisticOut]


type StudyStatisticsOut = Annotated[
    WeeklyStudyStatisticsOut | MonthlyStudyStatisticsOut,
    Field(discriminator="period"),
]
