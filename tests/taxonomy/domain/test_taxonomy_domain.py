from datetime import UTC, datetime, timedelta

import pytest
from uuid6 import uuid7

from src.modules.taxonomy import domain

NOW = datetime(2026, 8, 17, 8, 0, tzinfo=UTC)


def category_id() -> domain.CategoryId:
    return domain.CategoryId(uuid7())


def user_id() -> domain.UserId:
    return domain.UserId(uuid7())


def category(
    *, name: str = "Programming", parent_id: domain.CategoryId | None = None
) -> domain.Category:
    return domain.Category(
        category_id=category_id(),
        name=name,
        parent_id=parent_id,
        created_by=user_id(),
        created_at=NOW,
    )


def test_category_creation_normalizes_name_and_records_fact() -> None:
    aggregate = category(name="  PyThOn  ")

    assert aggregate.name == "PyThOn"
    assert aggregate.normalized_name == "python"
    assert aggregate.status is domain.CategoryStatus.ACTIVE
    assert isinstance(aggregate.events[0], domain.CategoryCreated)


@pytest.mark.parametrize("name", ["", "   ", "x" * 256])
def test_invalid_category_names_are_rejected(name: str) -> None:
    with pytest.raises(domain.InvalidCategoryName):
        category(name=name)


def test_parent_is_an_immutable_creation_fact() -> None:
    parent_id = category_id()
    aggregate = category(parent_id=parent_id)

    assert aggregate.parent_id == parent_id
    assert not hasattr(aggregate, "move")


def test_rename_uses_normalized_equality_and_records_real_changes() -> None:
    actor = user_id()
    aggregate = category(name="Python")
    aggregate.collect_events()

    aggregate.rename(name=" PYTHON ", renamed_by=actor, at=NOW + timedelta(minutes=1))
    assert aggregate.events == []

    aggregate.rename(name="Rust", renamed_by=actor, at=NOW + timedelta(minutes=2))
    assert aggregate.name == "Rust"
    assert aggregate.normalized_name == "rust"
    assert isinstance(aggregate.events[0], domain.CategoryRenamed)


def test_archive_is_terminal_and_blocks_children_and_rename() -> None:
    actor = user_id()
    aggregate = category()
    aggregate.collect_events()
    archived_at = NOW + timedelta(minutes=1)

    aggregate.archive(archived_by=actor, at=archived_at)
    aggregate.archive(archived_by=actor, at=archived_at + timedelta(minutes=1))

    assert aggregate.status is domain.CategoryStatus.ARCHIVED
    assert aggregate.archived_at == archived_at
    assert len(aggregate.events) == 1
    assert isinstance(aggregate.events[0], domain.CategoryArchived)
    with pytest.raises(domain.CategoryArchivedError):
        aggregate.assert_can_accept_child()

    with pytest.raises(domain.CategoryArchivedError):
        aggregate.rename(
            name="New name", renamed_by=actor, at=archived_at + timedelta(minutes=1)
        )


def test_rehydration_is_event_free_and_validates_lifecycle() -> None:
    aggregate = domain.Category.rehydrate(
        category_id=category_id(),
        name="Python",
        normalized_name="python",
        parent_id=None,
        status=domain.CategoryStatus.ACTIVE,
        created_at=NOW,
        updated_at=NOW,
        archived_at=None,
    )

    assert aggregate.events == []

    with pytest.raises(ValueError, match="archive time"):
        domain.Category.rehydrate(
            category_id=category_id(),
            name="Python",
            normalized_name="python",
            parent_id=None,
            status=domain.CategoryStatus.ARCHIVED,
            created_at=NOW,
            updated_at=NOW,
            archived_at=None,
        )


def test_taxonomy_timestamps_must_be_utc_and_chronological() -> None:
    aggregate = category()

    with pytest.raises(ValueError, match="timezone-aware UTC"):
        aggregate.archive(archived_by=user_id(), at=NOW.replace(tzinfo=None))

    with pytest.raises(ValueError, match="cannot precede"):
        aggregate.rename(
            name="Earlier", renamed_by=user_id(), at=NOW - timedelta(seconds=1)
        )
