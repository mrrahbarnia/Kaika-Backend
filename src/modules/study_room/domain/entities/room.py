from dataclasses import dataclass

from src.modules.identity_provider.domain import UserID

from ..value_objects import (
    RoomID,
    RoomInviteCode,
    RoomPrivacy,
)


@dataclass
class Room:
    id: RoomID
    name: str
    invite_code: RoomInviteCode
    privacy: RoomPrivacy
    owner_id: UserID
    description: str | None = None

    @classmethod
    def create(
        cls,
        id: RoomID,
        name: str,
        description: str | None,
        invite_code: RoomInviteCode,
        privacy: RoomPrivacy,
        owner_id: UserID,
    ) -> "Room":
        return Room(
            id=id,
            name=name,
            description=description,
            invite_code=invite_code,
            privacy=privacy,
            owner_id=owner_id,
        )
