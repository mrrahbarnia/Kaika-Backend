from dataclasses import dataclass

from .. import domain


@dataclass(frozen=True)
class CatalogItemView:
    item_id: domain.CatalogItemId
    parent_id: domain.CatalogItemId | None
    name: str
    item_type: domain.CatalogItemType



@dataclass(frozen=True)
class InstructorView:
    instructor_id: domain.InstructorId
    name: str
    catalog_ids: tuple[domain.CatalogItemId, ...]


@dataclass(frozen=True)
class ResourceView:
    resource_id: domain.ResourceId
    name: str


@dataclass(frozen=True)
class DatasetReadResult[T]:
    version: int
    items: tuple[T, ...] | None

    @property
    def not_modified(self) -> bool:
        return self.items is None


@dataclass(frozen=True)
class DatasetReconciliationResult:
    version: int
    inserted_count: int
    updated_count: int
    restored_count: int
    deleted_count: int

    @property
    def changed(self) -> bool:
        return any(
            (
                self.inserted_count,
                self.updated_count,
                self.restored_count,
                self.deleted_count,
            )
        )


@dataclass(frozen=True)
class DirectoryReconciliationResult:
    catalog: DatasetReconciliationResult
    instructors: DatasetReconciliationResult
    resources: DatasetReconciliationResult

    @property
    def changed(self) -> bool:
        return any(
            (
                self.catalog.changed,
                self.instructors.changed,
                self.resources.changed,
            )
        )
