from dataclasses import dataclass
from datetime import datetime

from src.shared.const import AggregateRoot

from . import errors, types


@dataclass(frozen=True, kw_only=True)
class ResourceManifestItem:
    resource_id: types.ResourceId
    name: str


def validate_resource_manifest(
    items: tuple[ResourceManifestItem, ...],
) -> tuple[ResourceManifestItem, ...]:
    by_id: dict[types.ResourceId, ResourceManifestItem] = {}
    for item in items:
        if item.resource_id in by_id:
            raise errors.InvalidResourceManifest("resource IDs must be unique")
        if not item.name.strip():
            raise errors.InvalidResourceManifest("resource names must not be empty")
        if len(item.name) > 255:
            raise errors.InvalidResourceManifest(
                "resource names must not exceed 255 characters"
            )
        by_id[item.resource_id] = item
    return items


class ResourceRevision(AggregateRoot):
    def __init__(self, *, version: int) -> None:
        super().__init__()
        if version < 0:
            raise ValueError("resource version must not be negative")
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
            raise ValueError("resource reconciliation counts must not be negative")
        if not any(counts):
            return False
        offset = at.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError("resource timestamps must be timezone-aware UTC")

        self.version += 1
        # self._record(
        #     events.ResourcesReconciled(
        #         version=self.version,
        #         inserted_count=inserted_count,
        #         updated_count=updated_count,
        #         restored_count=restored_count,
        #         deleted_count=deleted_count,
        #         occurred_at=at,
        #     )
        # )
        return True
