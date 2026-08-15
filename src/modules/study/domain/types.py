from typing import NewType
from uuid import UUID

RoomId = NewType("RoomId", UUID)
UserId = NewType("UserId", UUID)
SessionId = NewType("SessionId", UUID)
ContributionId = NewType("ContributionId", UUID)
XPTransactionId = NewType("XPTransactionId", UUID)
CategoryId = NewType("CategoryId", UUID)
JoinRequestId = NewType("JoinRequestId", UUID)
