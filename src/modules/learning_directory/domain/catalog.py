from dataclasses import dataclass
from datetime import datetime

from src.shared.const import AggregateRoot

from . import errors, types


@dataclass(frozen=True, kw_only=True)
class CatalogManifestItem:
    item_id: types.CatalogItemId
    parent_id: types.CatalogItemId | None
    name: str
    item_type: types.CatalogItemType


ALLOWED_PARENT_TYPES: dict[types.CatalogItemType, frozenset[types.CatalogItemType]] = {
    types.CatalogItemType.SUBJECT: frozenset(),
    types.CatalogItemType.COURSE: frozenset({types.CatalogItemType.SUBJECT}),
    types.CatalogItemType.CHAPTER: frozenset({types.CatalogItemType.COURSE}),
    types.CatalogItemType.SECTION: frozenset({types.CatalogItemType.CHAPTER}),
}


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

        if item.item_type is types.CatalogItemType.SUBJECT:
            if item.parent_id is not None:
                raise errors.InvalidCatalogManifest(
                    f"subject catalog item {item.item_id} cannot have a parent"
                )

        else:
            if item.parent_id is None:
                raise errors.InvalidCatalogManifest(
                    f"catalog item {item.item_id} of type {item.item_type} must have a parent"
                )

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

    for item in items:
        if item.parent_id is not None:
            parent = by_id[item.parent_id]
            allowed = ALLOWED_PARENT_TYPES[item.item_type]
            if parent.item_type not in allowed:
                raise errors.InvalidCatalogManifest(
                    f"catalog item {item.item_id} of type {item.item_type} "
                    f"cannot have a parent of type {parent.item_type}"
                )

    return items


@dataclass(frozen=True, kw_only=True)
class CatalogItemNode:
    item_id: types.CatalogItemId
    parent_id: types.CatalogItemId | None
    item_type: types.CatalogItemType


def is_valid_section_leaf(
    nodes_by_id: dict[types.CatalogItemId, CatalogItemNode],
    *,
    section_id: types.CatalogItemId,
    allowed_ids: frozenset[types.CatalogItemId],
) -> bool:
    section = nodes_by_id.get(section_id)
    if (
        section is None
        or section.item_id not in allowed_ids
        or section.item_type is not types.CatalogItemType.SECTION
        or section.parent_id is None
    ):
        return False

    chapter = nodes_by_id.get(section.parent_id)
    if (
        chapter is None
        or chapter.item_id not in allowed_ids
        or chapter.item_type is not types.CatalogItemType.CHAPTER
        or chapter.parent_id is None
    ):
        return False

    course = nodes_by_id.get(chapter.parent_id)
    return (
        course is not None
        and course.item_id in allowed_ids
        and course.item_type is types.CatalogItemType.COURSE
    )


def is_valid_subject(
    nodes_by_id: dict[types.CatalogItemId, CatalogItemNode],
    *,
    subject_id: types.CatalogItemId,
    allowed_ids: frozenset[types.CatalogItemId],
) -> bool:
    subject = nodes_by_id.get(subject_id)
    return (
        subject is not None
        and subject.item_id in allowed_ids
        and subject.item_type is types.CatalogItemType.SUBJECT
    )


def is_valid_subject_section(
    nodes_by_id: dict[types.CatalogItemId, CatalogItemNode],
    *,
    subject_id: types.CatalogItemId,
    section_id: types.CatalogItemId,
    allowed_ids: frozenset[types.CatalogItemId],
) -> bool:
    section = nodes_by_id.get(section_id)
    if (
        section is None
        or section.item_id not in allowed_ids
        or section.item_type is not types.CatalogItemType.SECTION
        or section.parent_id is None
    ):
        return False

    chapter = nodes_by_id.get(section.parent_id)
    if (
        chapter is None
        or chapter.item_id not in allowed_ids
        or chapter.item_type is not types.CatalogItemType.CHAPTER
        or chapter.parent_id is None
    ):
        return False

    course = nodes_by_id.get(chapter.parent_id)
    if (
        course is None
        or course.item_id not in allowed_ids
        or course.item_type is not types.CatalogItemType.COURSE
        or course.parent_id != subject_id
    ):
        return False

    return is_valid_subject(
        nodes_by_id,
        subject_id=subject_id,
        allowed_ids=allowed_ids,
    )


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
        return True
