from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from src.shared.utils import StrippedStr

from .... import domain


class CreateRoomIn(BaseModel):
    name: Annotated[StrippedStr, Field(max_length=255)]
    description: StrippedStr | None = None
    privacy: domain.RoomPrivacy
    category_ids: list[domain.CategoryID]


class CreateRoomOut(BaseModel):
    room_id: UUID
    invite_code: str


class EnterRoomOut(BaseModel):
    room_id: UUID
    user_id: UUID
    role: domain.RoomMemberRole
    status: domain.RoomMemberStatus


class CreateCategoryIn(BaseModel):
    name: Annotated[StrippedStr, Field(max_length=255)]
    parent_id: domain.CategoryID | None = None


class CreateCategoryOut(BaseModel):
    id: domain.CategoryID
    name: str
    parent_id: domain.CategoryID | None = None
