from typing import NewType
from uuid import UUID

LeaderboardId = NewType("LeaderboardId", UUID)
RoomId = NewType("RoomId", UUID)
SessionId = NewType("SessionId", UUID)
UserId = NewType("UserId", UUID)
