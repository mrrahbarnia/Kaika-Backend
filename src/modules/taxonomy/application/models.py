from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from .. import domain


class CategoryLookup(Protocol):
    # Other bounded contexts maybe need to check if category exist
    # This abstraction is used for this purpose.
    async def active_category_ids(
        self, category_ids: frozenset[UUID]
    ) -> frozenset[UUID]: ...


@dataclass(frozen=True)
class ActorContext:
    user_id: domain.UserId
    is_platform_admin: bool


@dataclass(frozen=True, kw_only=True)
class CreateCategoryCommand:
    name: str
    parent_id: domain.CategoryId | None = None


@dataclass(frozen=True, kw_only=True)
class RenameCategoryCommand:
    category_id: domain.CategoryId
    name: str


@dataclass(frozen=True)
class CategoryView:
    category_id: domain.CategoryId
    name: str
    parent_id: domain.CategoryId | None
    status: domain.CategoryStatus
    created_at: datetime
    updated_at: datetime
    has_children: bool


@dataclass(frozen=True)
class CategoryPage:
    items: tuple[CategoryView, ...]
    next_cursor: str | None
