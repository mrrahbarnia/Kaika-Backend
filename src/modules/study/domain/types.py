from typing import NewType
from uuid import UUID

RoomId = NewType("RoomId", UUID)
UserId = NewType("UserId", UUID)
SessionId = NewType("SessionId", UUID)
CategoryId = NewType("CategoryId", UUID)
JoinRequestId = NewType("JoinRequestId", UUID)
