from enum import StrEnum, auto


class RoomMemberRole(StrEnum):
    OWNER = auto()
    ADMIN = auto()
    MEMBER = auto()
