from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto

from src.shared.const import AggregateRoot

from . import errors, events, types


class RoomVisibility(StrEnum):
    VISIBLE = auto()
    HIDDEN = auto()


class RoomJoinPolicy(StrEnum):
    OPEN = auto()
    APPROVAL_REQUIRED = auto()


class RoomStatus(StrEnum):
    ACTIVE = auto()
    ARCHIVED = auto()
    SOFT_DELETED = auto()


class MembershipRole(StrEnum):
    OWNER = auto()
    ADMIN = auto()
    MEMBER = auto()


class MembershipStatus(StrEnum):
    ACTIVE = auto()
    LEFT = auto()


class JoinRequestStatus(StrEnum):
    PENDING = auto()
    ACCEPTED = auto()
    REJECTED = auto()


def _normalize_image(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise errors.InvalidRoomConfiguration("room image is required")
    if len(normalized) > 255:
        raise errors.InvalidRoomConfiguration(
            "room image must not exceed 255 characters"
        )
    return normalized


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("study timestamps must be timezone-aware UTC")


@dataclass
class RoomMembership:
    user_id: types.UserId
    role: MembershipRole
    joined_at: datetime
    status: MembershipStatus = MembershipStatus.ACTIVE
    left_at: datetime | None = None

    def __post_init__(self) -> None:
        _validate_utc(self.joined_at)

        if self.left_at is not None:
            _validate_utc(self.left_at)

        if (self.status is MembershipStatus.ACTIVE) and (self.left_at is not None):
            raise ValueError("active membership cannot have a leave time")

        if (self.status is MembershipStatus.LEFT) and (self.left_at is None):
            raise ValueError("left membership requires a leave time")

        if (self.left_at is not None) and (self.left_at < self.joined_at):
            raise ValueError("membership leave cannot precede join")

    @property
    def is_active(self) -> bool:
        return self.status is MembershipStatus.ACTIVE


@dataclass
class RoomJoinRequest:
    request_id: types.JoinRequestId
    user_id: types.UserId
    requested_at: datetime
    status: JoinRequestStatus = JoinRequestStatus.PENDING
    decided_at: datetime | None = None
    decided_by: types.UserId | None = None

    def __post_init__(self) -> None:
        _validate_utc(self.requested_at)

        if self.decided_at is not None:
            _validate_utc(self.decided_at)

        if (self.status is JoinRequestStatus.PENDING) and (
            (self.decided_at is not None) or (self.decided_by is not None)
        ):
            raise ValueError("pending request cannot have decision data")

        if (self.status is not JoinRequestStatus.PENDING) and (
            (self.decided_at is None) or (self.decided_by is None)
        ):
            raise ValueError("decided request requires decision data")

        if (self.decided_at is not None) and (self.decided_at < self.requested_at):
            raise ValueError("join decision cannot precede request")


class StudyRoom(AggregateRoot):
    def __init__(
        self,
        *,
        room_id: types.RoomId,
        owner_id: types.UserId,
        name: str,
        image: str,
        visibility: RoomVisibility,
        join_policy: RoomJoinPolicy,
        capacity: int | None,
        invitation_code: str,
        created_at: datetime,
        description: str | None,
    ) -> None:
        super().__init__()

        _validate_utc(created_at)

        if (not name.strip()) or (not invitation_code):
            raise errors.InvalidRoomConfiguration()

        if (capacity is not None) and (capacity < 1):
            raise errors.InvalidRoomConfiguration("capacity must be positive")

        self.room_id = room_id
        self._owner_id = owner_id
        self.name = name.strip()
        self.image = _normalize_image(image)
        self.description = description
        self.visibility = visibility
        self.join_policy = join_policy
        self.capacity = capacity
        self.invitation_code = invitation_code
        self.created_at = created_at
        self.status = RoomStatus.ACTIVE
        self.archived_at: datetime | None = None
        self.deleted_at: datetime | None = None
        self.deleted_by: types.UserId | None = None
        self.configuration_version = 1
        self._active_member_count = 1
        self._memberships: list[RoomMembership] = [
            RoomMembership(owner_id, MembershipRole.OWNER, created_at)
        ]
        self._requests: dict[types.JoinRequestId, RoomJoinRequest] = {}
        self._record(
            events.StudyRoomCreated(
                room_id=room_id, owner_id=owner_id, occurred_at=created_at
            )
        )

    @classmethod
    def rehydrate(
        cls,
        *,
        room_id: types.RoomId,
        owner_id: types.UserId,
        name: str,
        image: str,
        visibility: RoomVisibility,
        join_policy: RoomJoinPolicy,
        capacity: int | None,
        invitation_code: str,
        created_at: datetime,
        description: str | None,
        status: RoomStatus,
        archived_at: datetime | None,
        deleted_at: datetime | None,
        deleted_by: types.UserId | None,
        configuration_version: int,
        memberships: tuple[RoomMembership, ...],
        join_requests: tuple[RoomJoinRequest, ...],
        active_member_count: int | None = None,
    ) -> "StudyRoom":
        _validate_utc(created_at)

        for optional_timestamp in (archived_at, deleted_at):
            if optional_timestamp is not None:
                _validate_utc(optional_timestamp)

        if (
            (not name.strip())
            or (not invitation_code)
            or ((capacity is not None) and (capacity < 1))
        ):
            raise errors.InvalidRoomConfiguration()

        if (status is RoomStatus.ACTIVE) and (
            (archived_at is not None)
            or (deleted_at is not None)
            or (deleted_by is not None)
        ):
            raise errors.InvalidRoomConfiguration(
                "active room cannot have archive or deletion data"
            )

        if (status is RoomStatus.ARCHIVED) and (archived_at is None):
            raise errors.InvalidRoomConfiguration("archived room requires archive time")

        if (status is RoomStatus.SOFT_DELETED) and (
            (deleted_at is None) or (deleted_by is None)
        ):
            raise errors.InvalidRoomConfiguration(
                "soft-deleted room requires deletion data"
            )

        if configuration_version < 1:
            raise errors.InvalidRoomConfiguration(
                "configuration version must be positive"
            )

        resolved_active_member_count = (
            sum(membership.is_active for membership in memberships)
            if active_member_count is None
            else active_member_count
        )
        if resolved_active_member_count < 0:
            raise errors.InvalidRoomConfiguration(
                "active member count cannot be negative"
            )
        if capacity is not None and resolved_active_member_count > capacity:
            raise errors.InvalidRoomConfiguration(
                "active member count cannot exceed room capacity"
            )

        active_owners = [
            membership
            for membership in memberships
            if (membership.is_active) and (membership.role is MembershipRole.OWNER)
        ]
        owner_is_valid = (len(active_owners) == 1) and (
            active_owners[0].user_id == owner_id
        )
        deleted_owner_is_valid = (status is RoomStatus.SOFT_DELETED) and (
            not active_owners
        )
        if (not owner_is_valid) and (not deleted_owner_is_valid):
            raise errors.InvalidRoomConfiguration(
                "exactly one active owner membership is required"
            )

        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.room_id = room_id
        instance._owner_id = owner_id
        instance.name = name.strip()
        instance.image = _normalize_image(image)
        instance.description = description
        instance.visibility = visibility
        instance.join_policy = join_policy
        instance.capacity = capacity
        instance.invitation_code = invitation_code
        instance.created_at = created_at
        instance.status = status
        instance.archived_at = archived_at
        instance.deleted_at = deleted_at
        instance.deleted_by = deleted_by
        instance.configuration_version = configuration_version
        instance._active_member_count = resolved_active_member_count
        instance._memberships = list(memberships)
        instance._requests = {request.request_id: request for request in join_requests}
        return instance

    @property
    def memberships(self) -> tuple[RoomMembership, ...]:
        return tuple(self._memberships)

    @property
    def join_requests(self) -> tuple[RoomJoinRequest, ...]:
        return tuple(self._requests.values())

    @property
    def active_member_count(self) -> int:
        return self._active_member_count

    @property
    def owner_id(self) -> types.UserId:
        return self._owner_id

    def active_membership(self, user_id: types.UserId) -> RoomMembership | None:
        return next(
            (
                member
                for member in reversed(self._memberships)
                if member.user_id == user_id and member.is_active
            ),
            None,
        )

    def request_join(
        self,
        *,
        request_id: types.JoinRequestId,
        user_id: types.UserId,
        at: datetime,
    ) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)
        self._assert_admission_open(at)
        self._assert_not_member(user_id)

        if self.join_policy is not RoomJoinPolicy.APPROVAL_REQUIRED:
            raise errors.JoinApprovalNotAllowed("room uses open admission")

        if any(
            (r.user_id == user_id) and (r.status is JoinRequestStatus.PENDING)
            for r in self._requests.values()
        ):
            raise errors.JoinRequestAlreadyExists()

        request = RoomJoinRequest(request_id, user_id, at)
        self._requests[request_id] = request

        self._record(
            events.StudyRoomJoinRequested(
                room_id=self.room_id,
                request_id=request_id,
                user_id=user_id,
                owner_id=self.owner_id,
                occurred_at=at,
            )
        )

    def join_open(self, *, user_id: types.UserId, at: datetime) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)
        self._assert_admission_open(at)
        self._assert_not_member(user_id)

        if self.join_policy is not RoomJoinPolicy.OPEN:
            raise errors.JoinApprovalNotAllowed("approval is required")

        self._add_member(user_id, at, accepted_by=None, request_id=None)

    def accept_join_request(
        self, *, request_id: types.JoinRequestId, decided_by: types.UserId, at: datetime
    ) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)
        self._assert_admission_open(at)
        self._assert_moderator(decided_by)

        request = self._pending_request(request_id)
        if at < request.requested_at:
            raise ValueError("join decision cannot precede request")

        self._assert_not_member(request.user_id)
        self._assert_capacity_available()

        request.status = JoinRequestStatus.ACCEPTED
        request.decided_at = at
        request.decided_by = decided_by
        self._add_member(
            request.user_id,
            at,
            accepted_by=decided_by,
            request_id=request_id,
        )

    def reject_join_request(
        self, *, request_id: types.JoinRequestId, decided_by: types.UserId, at: datetime
    ) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)
        self._assert_active(at)
        self._assert_moderator(decided_by)

        request = self._pending_request(request_id)
        if at < request.requested_at:
            raise ValueError("join decision cannot precede request")

        request.status = JoinRequestStatus.REJECTED
        request.decided_at = at
        request.decided_by = decided_by

        self._record(
            events.StudyRoomJoinRequestRejected(
                room_id=self.room_id,
                request_id=request_id,
                user_id=request.user_id,
                rejected_by=decided_by,
                owner_id=self.owner_id,
                occurred_at=at,
            )
        )

    def transfer_ownership(
        self,
        *,
        current_owner_id: types.UserId,
        new_owner_id: types.UserId,
        at: datetime,
    ) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)

        if current_owner_id != self.owner_id:
            raise errors.RoomOwnerRequired()

        new_owner = self.active_membership(new_owner_id)

        if (new_owner is None) or (new_owner_id == current_owner_id):
            raise errors.MemberNotFound()

        current_owner_membership = self.active_membership(current_owner_id)
        if current_owner_membership is None:
            raise errors.MemberNotFound()

        if at < max(new_owner.joined_at, current_owner_membership.joined_at):
            raise ValueError("ownership transfer cannot precede membership")

        current_owner_membership.role = MembershipRole.MEMBER

        new_owner.role = MembershipRole.OWNER
        self._owner_id = new_owner_id

        self._record(
            events.RoomOwnershipTransferred(
                room_id=self.room_id,
                previous_owner_id=current_owner_id,
                new_owner_id=new_owner_id,
                occurred_at=at,
            )
        )

    def leave(self, *, user_id: types.UserId, at: datetime) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)
        member = self.active_membership(user_id)

        if member is None:
            raise errors.MemberNotFound()

        if at < member.joined_at:
            raise ValueError("leave cannot precede join")

        if member.role is MembershipRole.OWNER:
            if self.active_member_count > 1:
                raise errors.OwnershipTransferRequired()

            self._mark_left(member, at)
            self._active_member_count -= 1
            self.soft_delete(deleted_by=user_id, at=at)

            self._record(
                events.UserLeftStudyRoom(
                    room_id=self.room_id,
                    user_id=user_id,
                    owner_id=self.owner_id,
                    occurred_at=at,
                )
            )
            return

        self._mark_left(member, at)
        self._active_member_count -= 1
        self._record(
            events.UserLeftStudyRoom(
                room_id=self.room_id,
                user_id=user_id,
                owner_id=self.owner_id,
                occurred_at=at,
            )
        )

    def assign_admin(
        self, *, user_id: types.UserId, assigned_by: types.UserId, at: datetime
    ) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)

        if assigned_by != self.owner_id:
            raise errors.RoomOwnerRequired()

        member = self.active_membership(user_id)

        if member is None:
            raise errors.MemberNotFound()

        if at < member.joined_at:
            raise ValueError("role assignment cannot precede membership")

        if member.role is not MembershipRole.MEMBER:
            raise errors.InvalidRoleChange()

        member.role = MembershipRole.ADMIN

        self._record(
            events.RoomAdminAssigned(
                room_id=self.room_id,
                user_id=user_id,
                assigned_by=assigned_by,
                occurred_at=at,
            )
        )

    def remove_admin(
        self, *, user_id: types.UserId, removed_by: types.UserId, at: datetime
    ) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)

        if removed_by != self.owner_id:
            raise errors.RoomOwnerRequired()

        member = self.active_membership(user_id)

        if member is None:
            raise errors.MemberNotFound()

        if at < member.joined_at:
            raise ValueError("role removal cannot precede membership")

        if member.role is not MembershipRole.ADMIN:
            raise errors.InvalidRoleChange()

        member.role = MembershipRole.MEMBER
        self._record(
            events.RoomAdminRemoved(
                room_id=self.room_id,
                user_id=user_id,
                removed_by=removed_by,
                occurred_at=at,
            )
        )

    def archive(self, *, archived_by: types.UserId, at: datetime) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)
        self._assert_active(at)

        if archived_by != self.owner_id:
            raise errors.RoomOwnerRequired()

        self.status = RoomStatus.ARCHIVED
        self.archived_at = at
        self._record(
            events.StudyRoomArchived(
                room_id=self.room_id, archived_by=archived_by, occurred_at=at
            )
        )

    def update_configuration(
        self,
        *,
        updated_by: types.UserId,
        name: str,
        image: str,
        description: str | None,
        visibility: RoomVisibility,
        join_policy: RoomJoinPolicy,
        capacity: int | None,
        at: datetime,
    ) -> bool:
        _validate_utc(at)
        self._assert_not_before_creation(at)

        if updated_by != self.owner_id:
            raise errors.RoomOwnerRequired()
        if self.status is not RoomStatus.ACTIVE:
            raise errors.RoomNotActive()

        normalized_name = name.strip()
        if not normalized_name:
            raise errors.InvalidRoomConfiguration("room name is required")
        normalized_image = _normalize_image(image)
        if capacity is not None and capacity < 1:
            raise errors.InvalidRoomConfiguration("capacity must be positive")
        if capacity is not None and capacity < self.active_member_count:
            raise errors.RoomCapacityBelowMembership()

        values_changed = (
            normalized_name != self.name
            or normalized_image != self.image
            or description != self.description
            or visibility is not self.visibility
            or join_policy is not self.join_policy
            or capacity != self.capacity
        )
        if not values_changed:
            return False

        self.name = normalized_name
        self.image = normalized_image
        self.description = description
        self.visibility = visibility
        self.join_policy = join_policy
        self.capacity = capacity
        self.configuration_version += 1
        self._record(
            events.StudyRoomConfigurationUpdated(
                room_id=self.room_id,
                owner_id=updated_by,
                configuration_version=self.configuration_version,
                occurred_at=at,
            )
        )
        return True

    def remove_member(
        self, *, user_id: types.UserId, removed_by: types.UserId, at: datetime
    ) -> None:
        _validate_utc(at)
        self._assert_not_before_creation(at)

        self._assert_moderator(removed_by)

        if self.status is not RoomStatus.ACTIVE:
            raise errors.RoomNotActive()

        if user_id == self.owner_id:
            raise errors.MemberRemovalNotAllowed("owner cannot remove themselves")

        member = self.active_membership(user_id)
        if member is None:
            raise errors.MemberNotFound()

        if (removed_by != self.owner_id) and (member.role is not MembershipRole.MEMBER):
            raise errors.MemberRemovalNotAllowed(
                "admins may remove ordinary members only"
            )

        if at < member.joined_at:
            raise ValueError("member removal cannot precede membership")

        self._mark_left(member, at)
        self._active_member_count -= 1
        self._record(
            events.UserRemovedFromStudyRoom(
                room_id=self.room_id,
                user_id=user_id,
                removed_by=removed_by,
                owner_id=self.owner_id,
                occurred_at=at,
            )
        )

    def soft_delete(self, *, deleted_by: types.UserId, at: datetime) -> None:
        _validate_utc(at)

        self._assert_not_before_creation(at)

        if self.status is RoomStatus.SOFT_DELETED:
            return

        self.status = RoomStatus.SOFT_DELETED
        self.deleted_at = at
        self.deleted_by = deleted_by
        self._record(
            events.StudyRoomSoftDeleted(
                room_id=self.room_id, deleted_by=deleted_by, occurred_at=at
            )
        )

    def assert_session_can_start(self, *, user_id: types.UserId, at: datetime) -> None:
        self.assert_session_start_allowed(
            status=self.status,
            created_at=self.created_at,
            has_active_membership=self.active_membership(user_id) is not None,
            at=at,
        )

    @staticmethod
    def assert_session_start_allowed(
        *,
        status: RoomStatus,
        created_at: datetime,
        has_active_membership: bool,
        at: datetime,
    ) -> None:
        _validate_utc(at)
        _validate_utc(created_at)
        if at < created_at:
            raise ValueError("room action cannot precede creation")

        if status is not RoomStatus.ACTIVE:
            raise errors.SessionNotAllowed(str(errors.RoomNotActive()))

        if not has_active_membership:
            raise errors.SessionNotAllowed("active membership required")

    def _assert_active(self, at: datetime) -> None:
        if self.status is not RoomStatus.ACTIVE:
            raise errors.RoomNotActive()

    def _assert_admission_open(self, at: datetime) -> None:
        self._assert_active(at)
        self._assert_capacity_available()

    def _assert_capacity_available(self) -> None:
        if self.capacity is not None and self.active_member_count >= self.capacity:
            raise errors.RoomCapacityReached()

    def _assert_not_before_creation(self, at: datetime) -> None:
        if at < self.created_at:
            raise ValueError("room action cannot precede creation")

    def _assert_not_member(self, user_id: types.UserId) -> None:
        if self.active_membership(user_id):
            raise errors.AlreadyRoomMember()

    def _assert_moderator(self, user_id: types.UserId) -> None:
        member = self.active_membership(user_id)

        if (member is None) or (
            member.role
            not in (
                MembershipRole.OWNER,
                MembershipRole.ADMIN,
            )
        ):
            raise errors.RoomModeratorRequired()

    def _pending_request(self, request_id: types.JoinRequestId) -> RoomJoinRequest:
        request = self._requests.get(request_id)
        if (request is None) or (request.status is not JoinRequestStatus.PENDING):
            raise errors.JoinRequestNotFound()

        return request

    def _add_member(
        self,
        user_id: types.UserId,
        at: datetime,
        *,
        accepted_by: types.UserId | None,
        request_id: types.JoinRequestId | None,
    ) -> None:
        if self.capacity is not None and self.active_member_count >= self.capacity:
            raise errors.RoomCapacityReached()

        self._memberships.append(RoomMembership(user_id, MembershipRole.MEMBER, at))
        self._active_member_count += 1
        self._record(
            events.UserJoinedStudyRoom(
                room_id=self.room_id,
                user_id=user_id,
                request_id=request_id,
                owner_id=self.owner_id,
                accepted_by=accepted_by,
                occurred_at=at,
            )
        )

    @staticmethod
    def _mark_left(member: RoomMembership, at: datetime) -> None:
        member.status = MembershipStatus.LEFT
        member.left_at = at
