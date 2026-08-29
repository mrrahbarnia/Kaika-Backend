from typing import NewType
from uuid import UUID

RoomId = NewType("RoomId", UUID)
CatalogId = NewType("CatalogId", UUID)
UserId = NewType("UserId", UUID)
SessionId = NewType("SessionId", UUID)
PlanBlockId = NewType("PlanBlockId", UUID)
ReflectionId = NewType("ReflectionId", UUID)
JoinRequestId = NewType("JoinRequestId", UUID)
