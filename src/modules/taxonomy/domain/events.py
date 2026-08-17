from dataclasses import dataclass

from src.shared.const import DomainEvent

from .types import CategoryId, UserId


@dataclass(frozen=True, kw_only=True)
class CategoryCreated(DomainEvent):
    category_id: CategoryId
    parent_id: CategoryId | None
    name: str
    created_by: UserId


@dataclass(frozen=True, kw_only=True)
class CategoryRenamed(DomainEvent):
    category_id: CategoryId
    previous_name: str
    name: str
    renamed_by: UserId


@dataclass(frozen=True, kw_only=True)
class CategoryArchived(DomainEvent):
    category_id: CategoryId
    archived_by: UserId
