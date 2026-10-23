from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum, auto
from typing import Generic, TypeVar

from .. import domain


@dataclass(frozen=True)
class ActorContext:
    user_id: domain.UserId
    is_platform_admin: bool
    is_student: bool = True
    is_counselor: bool = False


@dataclass(frozen=True, kw_only=True)
class CreateRoomCommand:
    name: str
    image: str
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    capacity: int | None
    description: str | None = None


@dataclass(frozen=True)
class CreateRoomResult:
    room_id: domain.RoomId
    invitation_code: str


@dataclass(frozen=True, kw_only=True)
class JoinRoomCommand:
    room_id: domain.RoomId


@dataclass(frozen=True, kw_only=True)
class DecideJoinRequestCommand:
    room_id: domain.RoomId
    request_id: domain.JoinRequestId


@dataclass(frozen=True, kw_only=True)
class ChangeRoomMemberCommand:
    room_id: domain.RoomId
    user_id: domain.UserId


class MemberRoleChange(StrEnum):
    OWNER = auto()
    ADMIN = auto()
    MEMBER = auto()


@dataclass(frozen=True, kw_only=True)
class ChangeMemberRoleCommand:
    room_id: domain.RoomId
    user_id: domain.UserId
    role: MemberRoleChange


class JoinRequestDecision(StrEnum):
    ACCEPTED = auto()
    REJECTED = auto()


@dataclass(frozen=True, kw_only=True)
class ResolveJoinRequestCommand:
    room_id: domain.RoomId
    request_id: domain.JoinRequestId
    decision: JoinRequestDecision


class EditableRoomField(StrEnum):
    NAME = auto()
    IMAGE = auto()
    DESCRIPTION = auto()
    VISIBILITY = auto()
    JOIN_POLICY = auto()
    CAPACITY = auto()


@dataclass(frozen=True, kw_only=True)
class EditRoomCommand:
    room_id: domain.RoomId
    fields: frozenset[EditableRoomField]
    name: str | None = None
    image: str | None = None
    description: str | None = None
    visibility: domain.RoomVisibility | None = None
    join_policy: domain.RoomJoinPolicy | None = None
    capacity: int | None = None


@dataclass(frozen=True, kw_only=True)
class StartSessionCommand:
    room_id: domain.RoomId
    mode: domain.StudySessionMode
    planned_duration_minutes: int | None = None
    catalog_id: domain.CatalogId | None = None
    plan_block_id: domain.PlanBlockId | None = None


@dataclass(frozen=True, kw_only=True)
class StartSessionResult:
    session_id: domain.SessionId
    mode: domain.StudySessionMode
    planned_duration_minutes: int | None
    started_at: datetime
    stale_at: datetime


@dataclass(frozen=True, kw_only=True)
class PlannedBlockProgressView:
    plan_block_id: domain.PlanBlockId
    completed_seconds: int


@dataclass(frozen=True, kw_only=True)
class PlannedBlockProgressResult:
    items: tuple[PlannedBlockProgressView, ...]
    calculated_at: datetime


@dataclass(frozen=True, kw_only=True)
class SubmitSessionReflectionCommand:
    session_id: domain.SessionId
    lesson_key: domain.LessonKey
    subject_keys: frozenset[domain.SubjectKey]
    custom_lesson: str | None = None


@dataclass(frozen=True)
class SubmitSessionReflectionResult:
    reflection_id: domain.ReflectionId
    question_key: domain.ReflectionQuestionKey


@dataclass(frozen=True, kw_only=True)
class AnswerSessionReflectionCommand:
    reflection_id: domain.ReflectionId
    answer_key: str


class AdmissionStatus(StrEnum):
    JOINED = auto()
    PENDING = auto()


class RoomSort(StrEnum):
    NEWEST = auto()
    MEMBERS = auto()
    ONLINE_MEMBERS = auto()


class RoomCallerStatus(StrEnum):
    MEMBER = auto()
    NOT_MEMBER = auto()
    PENDING = auto()


@dataclass(frozen=True)
class AdmissionResult:
    status: AdmissionStatus
    request_id: domain.JoinRequestId | None = None


@dataclass(frozen=True)
class RoomSummary:
    room_id: domain.RoomId
    name: str
    image: str
    description: str | None
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    capacity: int | None
    created_at: datetime


@dataclass(frozen=True)
class RoomNameView:
    room_id: domain.RoomId
    name: str


@dataclass(frozen=True)
class RoomNamesResult:
    items: tuple[RoomNameView, ...]


@dataclass(frozen=True)
class NewestRoomSummary:
    room_id: domain.RoomId
    name: str
    image: str
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    caller_status: RoomCallerStatus | None


@dataclass(frozen=True)
class MemberCountRoomSummary(NewestRoomSummary):
    capacity: int | None
    member_count: int


@dataclass(frozen=True)
class OnlineMemberCountRoomSummary(NewestRoomSummary):
    online_member_count: int


type RoomListSummary = (
    NewestRoomSummary | MemberCountRoomSummary | OnlineMemberCountRoomSummary
)


@dataclass(frozen=True)
class RoomDetail(RoomSummary):
    owner_id: domain.UserId
    status: domain.RoomStatus
    invitation_code: str | None


@dataclass(frozen=True)
class RoomDetailView:
    room_id: domain.RoomId
    name: str
    image: str
    description: str | None
    join_policy: domain.RoomJoinPolicy
    capacity: int | None
    member_count: int
    invitation_code: str | None
    role: domain.MembershipRole | None
    has_pending_join_request: bool | None
    pending_join_request_count: int | None


@dataclass(frozen=True)
class MembershipView:
    user_id: domain.UserId
    role: domain.MembershipRole
    joined_at: datetime


@dataclass(frozen=True)
class JoinRequestView:
    request_id: domain.JoinRequestId
    user_id: domain.UserId
    requested_at: datetime


@dataclass(frozen=True)
class SessionView:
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


@dataclass(frozen=True)
class LongestActiveSessionView:
    user_id: domain.UserId
    session_time_min: int


@dataclass(frozen=True)
class ActiveRoomSessionSummary:
    active_members: int
    longest_sessions: tuple[LongestActiveSessionView, ...]


T = TypeVar("T")


@dataclass(frozen=True)
class CursorPage(Generic[T]):
    items: tuple[T, ...]
    next_cursor: str | None


@dataclass(frozen=True)
class RoomPage:
    items: tuple[RoomListSummary, ...]
    next_cursor: str | None
    total_count: int


class StudyStatisticsPeriod(StrEnum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"


@dataclass(frozen=True)
class DailyStudyStatistic:
    date: date
    study_minutes: int


@dataclass(frozen=True)
class MonthlyStudyStatistic:
    year: int
    month: int
    study_minutes: int


@dataclass(frozen=True)
class WeeklyStudyStatisticsView:
    total_minutes: int
    items: list[DailyStudyStatistic]
    period: StudyStatisticsPeriod = StudyStatisticsPeriod.WEEKLY


@dataclass(frozen=True)
class MonthlyStudyStatisticsView:
    total_minutes: int
    items: list[MonthlyStudyStatistic]
    period: StudyStatisticsPeriod = StudyStatisticsPeriod.MONTHLY


type StudyStatisticsView = WeeklyStudyStatisticsView | MonthlyStudyStatisticsView

