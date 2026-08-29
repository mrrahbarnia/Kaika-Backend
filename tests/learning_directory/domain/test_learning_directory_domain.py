from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.modules.learning_directory import domain

NOW = datetime.now(UTC)
pytestmark = pytest.mark.domain


def catalog_item(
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


def instructor_item(
    name: str,
    *,
    catalog_ids: tuple[domain.CatalogItemId, ...],
    instructor_id: domain.InstructorId | None = None,
) -> domain.InstructorManifestItem:
    return domain.InstructorManifestItem(
        instructor_id=instructor_id or domain.InstructorId(uuid4()),
        name=name,
        catalog_ids=catalog_ids,
    )


def resource_item(
    name: str, *, resource_id: domain.ResourceId | None = None
) -> domain.ResourceManifestItem:
    return domain.ResourceManifestItem(
        resource_id=resource_id or domain.ResourceId(uuid4()), name=name
    )


def test_catalog_manifest_accepts_an_arbitrary_depth_tree() -> None:
    root = catalog_item("root")
    middle = catalog_item("middle", parent_id=root.item_id)
    leaf = catalog_item("leaf", parent_id=middle.item_id)

    assert domain.validate_catalog_manifest((root, middle, leaf)) == (
        root,
        middle,
        leaf,
    )


def test_catalog_manifest_rejects_duplicate_missing_parent_and_cycle() -> None:
    root = catalog_item("root")
    duplicate = catalog_item("duplicate", item_id=root.item_id)
    with pytest.raises(domain.InvalidCatalogManifest, match="unique"):
        domain.validate_catalog_manifest((root, duplicate))

    with pytest.raises(domain.InvalidCatalogManifest, match="missing"):
        domain.validate_catalog_manifest(
            (catalog_item("orphan", parent_id=domain.CatalogItemId(uuid4())),)
        )

    first_id = domain.CatalogItemId(uuid4())
    second_id = domain.CatalogItemId(uuid4())
    with pytest.raises(domain.InvalidCatalogManifest, match="cycle"):
        domain.validate_catalog_manifest(
            (
                catalog_item("first", item_id=first_id, parent_id=second_id),
                catalog_item("second", item_id=second_id, parent_id=first_id),
            )
        )


def test_all_manifests_reject_blank_and_oversized_names() -> None:
    catalog = catalog_item("catalog")
    with pytest.raises(domain.InvalidCatalogManifest, match="empty"):
        domain.validate_catalog_manifest((catalog_item("  "),))
    with pytest.raises(domain.InvalidInstructorManifest, match="255"):
        domain.validate_instructor_manifest(
            (instructor_item("x" * 256, catalog_ids=(catalog.item_id,)),),
            catalog_items=(catalog,),
        )
    with pytest.raises(domain.InvalidResourceManifest, match="empty"):
        domain.validate_resource_manifest((resource_item("  "),))


def test_instructor_manifest_accepts_multiple_catalog_items() -> None:
    mathematics = catalog_item("mathematics")
    derivative = catalog_item("derivative", parent_id=mathematics.item_id)
    instructor = instructor_item(
        "John Doe", catalog_ids=(mathematics.item_id, derivative.item_id)
    )

    assert domain.validate_instructor_manifest(
        (instructor,), catalog_items=(mathematics, derivative)
    ) == (instructor,)


def test_instructor_manifest_rejects_invalid_ids_and_assignments() -> None:
    catalog = catalog_item("catalog")
    duplicate_id = domain.InstructorId(uuid4())
    duplicate = (
        instructor_item(
            "first", instructor_id=duplicate_id, catalog_ids=(catalog.item_id,)
        ),
        instructor_item(
            "second", instructor_id=duplicate_id, catalog_ids=(catalog.item_id,)
        ),
    )
    with pytest.raises(domain.InvalidInstructorManifest, match="IDs must be unique"):
        domain.validate_instructor_manifest(duplicate, catalog_items=(catalog,))

    with pytest.raises(domain.InvalidInstructorManifest, match="at least one"):
        domain.validate_instructor_manifest(
            (instructor_item("none", catalog_ids=()),), catalog_items=(catalog,)
        )

    with pytest.raises(domain.InvalidInstructorManifest, match="must be unique"):
        domain.validate_instructor_manifest(
            (
                instructor_item(
                    "duplicate catalogs",
                    catalog_ids=(catalog.item_id, catalog.item_id),
                ),
            ),
            catalog_items=(catalog,),
        )

    with pytest.raises(domain.InvalidInstructorManifest, match="must exist"):
        domain.validate_instructor_manifest(
            (
                instructor_item(
                    "missing catalog",
                    catalog_ids=(domain.CatalogItemId(uuid4()),),
                ),
            ),
            catalog_items=(catalog,),
        )


def test_resource_manifest_rejects_duplicate_ids() -> None:
    resource_id = domain.ResourceId(uuid4())
    with pytest.raises(domain.InvalidResourceManifest, match="unique"):
        domain.validate_resource_manifest(
            (
                resource_item("first", resource_id=resource_id),
                resource_item("second", resource_id=resource_id),
            )
        )


@pytest.mark.parametrize(
    ("revision", "event_type"),
    [
        (domain.CatalogRevision(version=4), domain.CatalogItemsReconciled),
        (domain.InstructorRevision(version=4), domain.InstructorsReconciled),
        (domain.ResourceRevision(version=4), domain.ResourcesReconciled),
    ],
)
def test_dataset_revisions_increment_independently_and_record_facts(
    revision: domain.CatalogRevision
    | domain.InstructorRevision
    | domain.ResourceRevision,
    event_type: type[
        domain.CatalogItemsReconciled
        | domain.InstructorsReconciled
        | domain.ResourcesReconciled
    ],
) -> None:
    assert not revision.record_reconciliation(
        inserted_count=0,
        updated_count=0,
        restored_count=0,
        deleted_count=0,
        at=NOW,
    )
    assert revision.version == 4
    assert revision.events == []

    assert revision.record_reconciliation(
        inserted_count=2,
        updated_count=1,
        restored_count=0,
        deleted_count=3,
        at=NOW,
    )
    assert revision.version == 5
    event = revision.events[0]
    assert isinstance(event, event_type)
    assert event.version == 5
    assert event.inserted_count == 2
    assert event.deleted_count == 3
