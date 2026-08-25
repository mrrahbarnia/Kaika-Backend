from dataclasses import dataclass

from .. import domain


@dataclass(frozen=True)
class CatalogItemView:
    item_id: domain.CatalogItemId
    parent_id: domain.CatalogItemId | None
    name: str


@dataclass(frozen=True)
class CatalogReadResult:
    version: int
    items: tuple[CatalogItemView, ...] | None

    @property
    def not_modified(self) -> bool:
        return self.items is None


@dataclass(frozen=True)
class CatalogReconciliationResult:
    version: int
    inserted_count: int
    renamed_count: int
    restored_count: int
    deleted_count: int

    @property
    def changed(self) -> bool:
        return any(
            (
                self.inserted_count,
                self.renamed_count,
                self.restored_count,
                self.deleted_count,
            )
        )
