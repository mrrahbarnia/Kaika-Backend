from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.modules.learning_catalog import domain

NOW = datetime.now(UTC)
pytestmark = pytest.mark.domain


def item(
    name: str,
    *,
    item_id: domain.CatalogItemId | None = None,
    parent_id: domain.CatalogItemId | None = None,
) -> domain.CatalogManifestItem:
    return domain.CatalogManifestItem(
        item_id=item_id or domain.CatalogItemId(uuid4()),
        parent_id=parent_id,
        name=name,
    )


def test_manifest_accepts_an_arbitrary_depth_tree() -> None:
    root = item("root")
    middle = item("middle", parent_id=root.item_id)
    leaf = item("leaf", parent_id=middle.item_id)

    assert domain.validate_manifest((root, middle, leaf)) == (root, middle, leaf)


def test_manifest_rejects_duplicate_missing_parent_and_cycle() -> None:
    root = item("root")
    duplicate = item("duplicate", item_id=root.item_id)
    with pytest.raises(domain.InvalidCatalogManifest, match="unique"):
        domain.validate_manifest((root, duplicate))

    with pytest.raises(domain.InvalidCatalogManifest, match="missing"):
        domain.validate_manifest(
            (item("orphan", parent_id=domain.CatalogItemId(uuid4())),)
        )

    first_id = domain.CatalogItemId(uuid4())
    second_id = domain.CatalogItemId(uuid4())
    with pytest.raises(domain.InvalidCatalogManifest, match="cycle"):
        domain.validate_manifest(
            (
                item("first", item_id=first_id, parent_id=second_id),
                item("second", item_id=second_id, parent_id=first_id),
            )
        )


def test_manifest_rejects_blank_and_oversized_names() -> None:
    with pytest.raises(domain.InvalidCatalogManifest, match="empty"):
        domain.validate_manifest((item("  "),))
    with pytest.raises(domain.InvalidCatalogManifest, match="255"):
        domain.validate_manifest((item("x" * 256),))


def test_revision_increments_once_and_records_reconciliation_fact() -> None:
    revision = domain.CatalogRevision(version=4)

    assert not revision.record_reconciliation(
        inserted_count=0,
        renamed_count=0,
        restored_count=0,
        deleted_count=0,
        at=NOW,
    )
    assert revision.version == 4
    assert revision.events == []

    assert revision.record_reconciliation(
        inserted_count=2,
        renamed_count=1,
        restored_count=0,
        deleted_count=3,
        at=NOW,
    )
    assert revision.version == 5
    event = revision.events[0]
    assert isinstance(event, domain.LearningCatalogReconciled)
    assert event.version == 5
    assert event.inserted_count == 2
    assert event.deleted_count == 3
