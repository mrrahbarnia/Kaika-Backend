from dataclasses import dataclass

from src.core.config import ENVS
from src.shared.const import DomainError


class InvalidRoomInviteCode(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True)
class RoomInviteCode:
    value: str

    def __post_init__(self) -> None:
        if len(self.value) != ENVS.VALIDATION.ROOM_INVITE_CODE_LENGTH:
            raise InvalidRoomInviteCode(
                message=f"Room invite code length must be {ENVS.VALIDATION.ROOM_INVITE_CODE_LENGTH}"
            )
