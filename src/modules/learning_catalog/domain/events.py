from dataclasses import dataclass

from src.shared.const import DomainEvent


@dataclass(frozen=True, kw_only=True)
class LearningCatalogReconciled(DomainEvent):
    version: int
    inserted_count: int
    renamed_count: int
    restored_count: int
    deleted_count: int
