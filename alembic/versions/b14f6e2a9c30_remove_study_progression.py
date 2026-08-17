"""remove Study progression and XP contribution tables

Revision ID: b14f6e2a9c30
Revises: 75d3c8b91e42
Create Date: 2026-08-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b14f6e2a9c30"
down_revision: str | Sequence[str] | None = "75d3c8b91e42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Remove Study features intentionally deferred beyond MVP."""
    op.drop_table("study_xp_grant_receipts")
    op.drop_table("study_room_contributions")
    op.drop_table("study_room_level_criteria")
    op.drop_table("study_room_level_requirements")
    op.drop_table("study_room_progressions")


def downgrade() -> None:
    """Restore the removed Study progression and XP contribution schema."""
    op.create_table(
        "study_room_progressions",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("current_level", sa.Integer(), nullable=False),
        sa.Column("total_contribution_xp", sa.Integer(), nullable=False),
        sa.CheckConstraint("current_level >= 1", name="ck_study_progression_level"),
        sa.CheckConstraint(
            "total_contribution_xp >= 0", name="ck_study_progression_xp"
        ),
        sa.ForeignKeyConstraint(
            ["room_id"], ["study_rooms.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("room_id"),
    )
    op.create_table(
        "study_room_level_requirements",
        sa.Column("level", sa.Integer(), nullable=False),
        sa.CheckConstraint("level >= 1", name="ck_study_level_requirement_level"),
        sa.PrimaryKeyConstraint("level"),
    )
    op.create_table(
        "study_room_level_criteria",
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("metric", sa.String(64), nullable=False),
        sa.Column("threshold", sa.Integer(), nullable=False),
        sa.CheckConstraint("threshold >= 0", name="ck_study_level_criterion_threshold"),
        sa.ForeignKeyConstraint(
            ["level"],
            ["study_room_level_requirements.level"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("level", "metric"),
    )
    op.create_table(
        "study_room_contributions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("xp_transaction_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_study_contribution_amount"),
        sa.ForeignKeyConstraint(
            ["room_id"], ["study_rooms.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("xp_transaction_id"),
    )
    op.create_index(
        "ix_study_room_contributions_room_id",
        "study_room_contributions",
        ["room_id"],
    )
    op.create_index(
        "ix_study_room_contributions_user_id",
        "study_room_contributions",
        ["user_id"],
    )
    op.create_index(
        "ix_study_room_contributions_occurred_at",
        "study_room_contributions",
        ["occurred_at"],
    )
    op.create_table(
        "study_xp_grant_receipts",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("xp_transaction_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=True),
        sa.Column("contribution_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("event_id"),
        sa.UniqueConstraint("xp_transaction_id"),
    )
    op.create_index(
        "ix_study_xp_grant_receipts_user_id",
        "study_xp_grant_receipts",
        ["user_id"],
    )
