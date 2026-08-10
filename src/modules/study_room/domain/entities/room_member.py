from dataclasses import dataclass

from src.modules.identity_provider.domain import UserID

from ..value_objects import RoomID, RoomMemberRole, RoomMemberStatus, RoomPrivacy
from .room import Room


@dataclass
class RoomMember:
    room_id: RoomID
    user_id: UserID
    role: RoomMemberRole
    status: RoomMemberStatus

    @classmethod
    def create(
        cls,
        room_id: RoomID,
        user_id: UserID,
        role: RoomMemberRole,
        status: RoomMemberStatus,
    ) -> "RoomMember":

        return RoomMember(
            room_id=room_id,
            user_id=user_id,
            role=role,
            status=status,
        )

    @classmethod
    def entering_member(cls, room: Room, user_id: UserID) -> "RoomMember":
        status = (
            RoomMemberStatus.ACTIVE
            if room.privacy == RoomPrivacy.PUBLIC
            else RoomMemberStatus.WAITING
        )
        return RoomMember(
            room_id=room.id,
            user_id=user_id,
            role=RoomMemberRole.MEMBER,
            status=status,
        )
