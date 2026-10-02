# from dataclasses import dataclass
#
# from src.shared.const import DomainEvent
#
#
# @dataclass(frozen=True, kw_only=True)
# class CatalogItemsReconciled(DomainEvent):
#     version: int
#     inserted_count: int
#     updated_count: int
#     restored_count: int
#     deleted_count: int
#
#
# @dataclass(frozen=True, kw_only=True)
# class InstructorsReconciled(DomainEvent):
#     version: int
#     inserted_count: int
#     updated_count: int
#     restored_count: int
#     deleted_count: int
#
#
# @dataclass(frozen=True, kw_only=True)
# class ResourcesReconciled(DomainEvent):
#     version: int
#     inserted_count: int
#     updated_count: int
#     restored_count: int
#     deleted_count: int
#
#
# @dataclass(frozen=True, kw_only=True)
# class AcademicStructureReconciled(DomainEvent):
#     version: int
#     inserted_count: int
#     updated_count: int
#     restored_count: int
#     deleted_count: int
