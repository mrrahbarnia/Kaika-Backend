from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto
from typing import Generic, TypeVar

from .. import domain


class PlatformRole(StrEnum):
    ADMIN = auto()
    USER = auto()


@dataclass(frozen=True)
class ActorContext:
    user_id: domain.UserId
    platform_role: PlatformRole

    @property
    def is_platform_admin(self) -> bool:
        return self.platform_role is PlatformRole.ADMIN


@dataclass(frozen=True, kw_only=True)
class CreateRoomCommand:
    name: str
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    capacity: int
    description: str = ""
    category_ids: frozenset[domain.CategoryId] = frozenset()
    closes_at: datetime | None = None


@dataclass(frozen=True)
class CreateRoomResult:
    room_id: domain.RoomId
    invitation_code: str


@dataclass(frozen=True, kw_only=True)
class JoinRoomCommand:
    room_id: domain.RoomId
    invitation_code: str | None = None


@dataclass(frozen=True, kw_only=True)
class DecideJoinRequestCommand:
    room_id: domain.RoomId
    request_id: domain.JoinRequestId


@dataclass(frozen=True, kw_only=True)
class ChangeRoomMemberCommand:
    room_id: domain.RoomId
    user_id: domain.UserId


@dataclass(frozen=True, kw_only=True)
class StartSessionCommand:
    room_id: domain.RoomId


@dataclass(frozen=True)
class RoomSummary:
    room_id: domain.RoomId
    name: str
    description: str
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    capacity: int
    created_at: datetime
    closes_at: datetime | None


@dataclass(frozen=True)
class RoomDetail(RoomSummary):
    owner_id: domain.UserId
    status: domain.RoomStatus
    category_ids: frozenset[domain.CategoryId]
    invitation_code: str | None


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
    completed_at: datetime | None


T = TypeVar("T")


@dataclass(frozen=True)
class CursorPage(Generic[T]):
    items: tuple[T, ...]
    next_cursor: str | None
