from dataclasses import dataclass
from datetime import datetime

from src.shared.const import AggregateRoot

from . import errors, types
from .catalog import CatalogManifestItem


@dataclass(frozen=True, kw_only=True)
class InstructorManifestItem:
    instructor_id: types.InstructorId
    name: str
    catalog_ids: tuple[types.CatalogItemId, ...]


def validate_instructor_manifest(
    items: tuple[InstructorManifestItem, ...],
    *,
    catalog_items: tuple[CatalogManifestItem, ...],
) -> tuple[InstructorManifestItem, ...]:
    catalog_ids = {item.item_id for item in catalog_items}
    by_id: dict[types.InstructorId, InstructorManifestItem] = {}
    for item in items:
        if item.instructor_id in by_id:
            raise errors.InvalidInstructorManifest("instructor IDs must be unique")
        if not item.name.strip():
            raise errors.InvalidInstructorManifest("instructor names must not be empty")
        if len(item.name) > 255:
            raise errors.InvalidInstructorManifest(
                "instructor names must not exceed 255 characters"
            )
        if not item.catalog_ids:
            raise errors.InvalidInstructorManifest(
                "instructors require at least one catalog item"
            )
        if len(set(item.catalog_ids)) != len(item.catalog_ids):
            raise errors.InvalidInstructorManifest(
                "instructor catalog item IDs must be unique"
            )
        missing = set(item.catalog_ids) - catalog_ids
        if missing:
            raise errors.InvalidInstructorManifest(
                "instructor catalog item IDs must exist in the catalog manifest"
            )
        by_id[item.instructor_id] = item
    return items


class InstructorRevision(AggregateRoot):
    def __init__(self, *, version: int) -> None:
        super().__init__()
        if version < 0:
            raise ValueError("instructor version must not be negative")
        self.version = version

    def record_reconciliation(
        self,
        *,
        inserted_count: int,
        updated_count: int,
        restored_count: int,
        deleted_count: int,
        at: datetime,
    ) -> bool:
        counts = (inserted_count, updated_count, restored_count, deleted_count)
        if any(count < 0 for count in counts):
            raise ValueError("instructor reconciliation counts must not be negative")
        if not any(counts):
            return False
        offset = at.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError("instructor timestamps must be timezone-aware UTC")

        self.version += 1
        # self._record(
        #     events.InstructorsReconciled(
        #         version=self.version,
        #         inserted_count=inserted_count,
        #         updated_count=updated_count,
        #         restored_count=restored_count,
        #         deleted_count=deleted_count,
        #         occurred_at=at,
        #     )
        # )
        return True
