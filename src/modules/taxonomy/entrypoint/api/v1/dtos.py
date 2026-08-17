from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from src.shared.utils import StrippedStr

from ....domain import CategoryId


class CreateCategoryIn(BaseModel):
    name: Annotated[StrippedStr, Field(max_length=255)]
    parent_id: CategoryId | None = None


class RenameCategoryIn(BaseModel):
    name: Annotated[StrippedStr, Field(max_length=255)]


class CategoryOut(BaseModel):
    category_id: CategoryId
    name: str
    parent_id: CategoryId | None
    status: str
    created_at: datetime
    updated_at: datetime
    has_children: bool


class CategoryPageOut(BaseModel):
    items: tuple[CategoryOut, ...]
    next_cursor: str | None


class CreateCategoryOut(BaseModel):
    category_id: CategoryId


class ArchiveCategoryOut(BaseModel):
    archived_count: int
