from enum import StrEnum, auto
from typing import NewType
from uuid import UUID

UserID = NewType("UserID", UUID)


class RoleEnum(StrEnum):
    ADMIN = auto()
    USER = auto()
