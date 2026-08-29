from dataclasses import dataclass
from datetime import datetime

from src.shared.const import AggregateRoot

from . import errors, events, types


@dataclass(frozen=True, kw_only=True)
class CatalogManifestItem:
    item_id: types.CatalogItemId
    parent_id: types.CatalogItemId | None
    name: str


def validate_catalog_manifest(
    items: tuple[CatalogManifestItem, ...],
) -> tuple[CatalogManifestItem, ...]:
    by_id: dict[types.CatalogItemId, CatalogManifestItem] = {}

    for item in items:
        if item.item_id in by_id:
            raise errors.InvalidCatalogManifest("catalog item IDs must be unique")

        if not item.name.strip():
            raise errors.InvalidCatalogManifest("catalog item names must not be empty")

        if len(item.name) > 255:
            raise errors.InvalidCatalogManifest(
                "catalog item names must not exceed 255 characters"
            )

        if item.parent_id == item.item_id:
            raise errors.InvalidCatalogManifest("a catalog item cannot parent itself")

        by_id[item.item_id] = item

    for item in items:
        if (item.parent_id is not None) and (item.parent_id not in by_id):
            raise errors.InvalidCatalogManifest(
                f"catalog parent {item.parent_id} is missing from the manifest"
            )

    for item in items:
        visited: set[types.CatalogItemId] = set()
        current: CatalogManifestItem | None = item

        while current is not None:
            if current.item_id in visited:
                raise errors.InvalidCatalogManifest(
                    "catalog hierarchy contains a cycle"
                )
            visited.add(current.item_id)
            current = by_id.get(current.parent_id) if current.parent_id else None

    return items


class CatalogRevision(AggregateRoot):
    def __init__(self, *, version: int) -> None:
        super().__init__()
        if version < 0:
            raise ValueError("catalog version must not be negative")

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
            raise ValueError("catalog reconciliation counts must not be negative")

        if not any(counts):
            return False

        offset = at.utcoffset()
        if (offset is None) or (offset.total_seconds() != 0):
            raise ValueError("catalog timestamps must be timezone-aware UTC")

        self.version += 1
        self._record(
            events.CatalogItemsReconciled(
                version=self.version,
                inserted_count=inserted_count,
                updated_count=updated_count,
                restored_count=restored_count,
                deleted_count=deleted_count,
                occurred_at=at,
            )
        )

        return True
