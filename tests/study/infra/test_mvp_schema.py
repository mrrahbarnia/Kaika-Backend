import ast
from pathlib import Path

from src.modules.study import application, domain, infra
from src.modules.study.infra.db_models import (
    RoomMembershipModel,
    StudySessionModel,
)
from src.shared.infra import BaseModel

REMOVED_TABLES = [
    "study_xp_grant_receipts",
    "study_room_contributions",
    "study_room_level_criteria",
    "study_room_level_requirements",
    "study_room_progressions",
]


def test_study_public_api_has_no_progression_or_xp_consumer() -> None:
    removed_names = (
        "ContributionService",
        "ContributionView",
        "RoomContribution",
        "RoomContributionRepo",
        "RoomProgression",
        "RoomProgressionRepo",
        "XPGrantedV1",
    )

    for module in (application, domain, infra):
        assert all(not hasattr(module, name) for name in removed_names)


def test_global_active_session_constraint_remains_in_metadata() -> None:
    indexes = {index.name: index for index in StudySessionModel.__table__.indexes}
    constraint = indexes["uq_study_active_session_per_user"]

    assert constraint.unique is True
    assert [column.name for column in constraint.columns] == ["user_id"]
    assert str(constraint.dialect_options["postgresql"]["where"]) == (
        "status = 'active'"
    )


def test_active_membership_constraint_remains_in_metadata() -> None:
    indexes = {index.name: index for index in RoomMembershipModel.__table__.indexes}
    constraint = indexes["uq_study_active_membership"]

    assert constraint.unique is True
    assert [column.name for column in constraint.columns] == ["room_id", "user_id"]
    assert str(constraint.dialect_options["postgresql"]["where"]) == (
        "status = 'active'"
    )


def test_removed_tables_are_absent_from_current_metadata() -> None:
    assert set(REMOVED_TABLES).isdisjoint(BaseModel.metadata.tables)


def test_removal_migration_is_a_valid_follow_up_without_applying_it() -> None:
    project_root = Path(__file__).parents[3]
    migration_path = (
        project_root
        / "alembic"
        / "versions"
        / "b14f6e2a9c30_remove_study_progression.py"
    )
    source = migration_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(migration_path))
    compile(tree, str(migration_path), "exec")

    assignments = {
        node.target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and isinstance(node.value, ast.Constant)
    }
    upgrade = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "upgrade"
    )
    dropped_tables = [
        call.args[0].value
        for call in ast.walk(upgrade)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "drop_table"
        and len(call.args) == 1
        and isinstance(call.args[0], ast.Constant)
    ]

    assert assignments["revision"] == "b14f6e2a9c30"
    assert assignments["down_revision"] == "75d3c8b91e42"
    assert dropped_tables == REMOVED_TABLES
