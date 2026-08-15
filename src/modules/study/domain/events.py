from dataclasses import dataclass
from datetime import datetime

from src.shared.const import DomainEvent

from . import types


@dataclass(frozen=True, kw_only=True)
class StudyRoomCreated(DomainEvent):
    room_id: types.RoomId
    owner_id: types.UserId


@dataclass(frozen=True, kw_only=True)
class StudyRoomArchived(DomainEvent):
    room_id: types.RoomId
    archived_by: types.UserId


@dataclass(frozen=True, kw_only=True)
class StudyRoomSoftDeleted(DomainEvent):
    room_id: types.RoomId
    deleted_by: types.UserId


@dataclass(frozen=True, kw_only=True)
class RoomOwnershipTransferred(DomainEvent):
    room_id: types.RoomId
    previous_owner_id: types.UserId
    new_owner_id: types.UserId


@dataclass(frozen=True, kw_only=True)
class RoomInvitationCodeCreated(DomainEvent):
    room_id: types.RoomId


@dataclass(frozen=True, kw_only=True)
class StudyRoomJoinRequested(DomainEvent):
    room_id: types.RoomId
    request_id: types.JoinRequestId
    user_id: types.UserId


@dataclass(frozen=True, kw_only=True)
class UserJoinedStudyRoom(DomainEvent):
    room_id: types.RoomId
    user_id: types.UserId


@dataclass(frozen=True, kw_only=True)
class StudyRoomJoinRequestRejected(DomainEvent):
    room_id: types.RoomId
    request_id: types.JoinRequestId
    user_id: types.UserId
    rejected_by: types.UserId


@dataclass(frozen=True, kw_only=True)
class UserLeftStudyRoom(DomainEvent):
    room_id: types.RoomId
    user_id: types.UserId


@dataclass(frozen=True, kw_only=True)
class RoomAdminAssigned(DomainEvent):
    room_id: types.RoomId
    user_id: types.UserId
    assigned_by: types.UserId


@dataclass(frozen=True, kw_only=True)
class RoomAdminRemoved(DomainEvent):
    room_id: types.RoomId
    user_id: types.UserId
    removed_by: types.UserId


@dataclass(frozen=True, kw_only=True)
class StudySessionStarted(DomainEvent):
    session_id: types.SessionId
    room_id: types.RoomId
    user_id: types.UserId
    started_at: datetime


@dataclass(frozen=True, kw_only=True)
class StudySessionCompleted(DomainEvent):
    session_id: types.SessionId
    room_id: types.RoomId
    user_id: types.UserId
    completed_at: datetime


@dataclass(frozen=True, kw_only=True)
class RoomContributionAdded(DomainEvent):
    contribution_id: types.ContributionId
    room_id: types.RoomId
    user_id: types.UserId
    xp_transaction_id: types.XPTransactionId
    amount: int


@dataclass(frozen=True, kw_only=True)
class RoomLeveledUp(DomainEvent):
    room_id: types.RoomId
    previous_level: int
    new_level: int
