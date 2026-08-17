from datetime import datetime
from enum import StrEnum, auto

from src.shared.const import AggregateRoot

from . import errors, events
from .types import CategoryId, UserId


class CategoryStatus(StrEnum):
    ACTIVE = auto()
    ARCHIVED = auto()


def normalize_category_name(value: str) -> tuple[str, str]:
    display_name = value.strip()

    if (not display_name) or (len(display_name) > 255):
        raise errors.InvalidCategoryName(
            "category name must contain between 1 and 255 characters"
        )

    return display_name, display_name.casefold()


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()

    if (offset is None) or (offset.total_seconds() != 0):
        raise ValueError("taxonomy timestamps must be timezone-aware UTC")


class Category(AggregateRoot):
    def __init__(
        self,
        *,
        category_id: CategoryId,
        name: str,
        parent_id: CategoryId | None,
        created_by: UserId,
        created_at: datetime,
    ) -> None:
        super().__init__()
        _validate_utc(created_at)

        display_name, normalized_name = normalize_category_name(name)
        self.category_id = category_id
        self.name = display_name
        self.normalized_name = normalized_name
        self.parent_id = parent_id
        self.status = CategoryStatus.ACTIVE
        self.created_at = created_at
        self.updated_at = created_at
        self.archived_at: datetime | None = None
        self._record(
            events.CategoryCreated(
                category_id=category_id,
                parent_id=parent_id,
                name=display_name,
                created_by=created_by,
                occurred_at=created_at,
            )
        )

    @classmethod
    def rehydrate(
        cls,
        *,
        category_id: CategoryId,
        name: str,
        normalized_name: str,
        parent_id: CategoryId | None,
        status: CategoryStatus,
        created_at: datetime,
        updated_at: datetime,
        archived_at: datetime | None,
    ) -> "Category":
        for value in (created_at, updated_at):
            _validate_utc(value)

        if archived_at is not None:
            _validate_utc(archived_at)

        display_name, expected_normalized = normalize_category_name(name)
        if normalized_name != expected_normalized:
            raise errors.InvalidCategoryName(
                "stored normalized category name is invalid"
            )

        if updated_at < created_at:
            raise ValueError("category update cannot precede creation")

        if (status is CategoryStatus.ACTIVE) and (archived_at is not None):
            raise ValueError("active category cannot have an archive time")

        if (status is CategoryStatus.ARCHIVED) and (archived_at is None):
            raise ValueError("archived category requires an archive time")

        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)

        instance.category_id = category_id
        instance.name = display_name
        instance.normalized_name = normalized_name
        instance.parent_id = parent_id
        instance.status = status
        instance.created_at = created_at
        instance.updated_at = updated_at
        instance.archived_at = archived_at
        return instance

    @property
    def is_active(self) -> bool:
        return self.status is CategoryStatus.ACTIVE

    def assert_can_accept_child(self) -> None:
        if not self.is_active:
            raise errors.CategoryArchivedError("parent category is archived")

    def rename(self, *, name: str, renamed_by: UserId, at: datetime) -> None:
        _validate_utc(at)

        if not self.is_active:
            raise errors.CategoryArchivedError("archived category cannot be renamed")

        if at < self.updated_at:
            raise ValueError("rename cannot precede the previous update")

        display_name, normalized_name = normalize_category_name(name)
        if normalized_name == self.normalized_name:
            return

        previous_name = self.name
        self.name = display_name
        self.normalized_name = normalized_name
        self.updated_at = at
        self._record(
            events.CategoryRenamed(
                category_id=self.category_id,
                previous_name=previous_name,
                name=display_name,
                renamed_by=renamed_by,
                occurred_at=at,
            )
        )

    def archive(self, *, archived_by: UserId, at: datetime) -> None:
        _validate_utc(at)

        if not self.is_active:
            return

        if at < self.updated_at:
            raise ValueError("archive cannot precede the previous update")

        self.status = CategoryStatus.ARCHIVED
        self.archived_at = at
        self.updated_at = at
        self._record(
            events.CategoryArchived(
                category_id=self.category_id,
                archived_by=archived_by,
                occurred_at=at,
            )
        )
