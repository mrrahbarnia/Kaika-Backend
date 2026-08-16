"""rebuild Study bounded-context schema

Revision ID: c27a16d34a01
Revises: 90ff181d2019
Create Date: 2026-08-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c27a16d34a01"
down_revision: str | Sequence[str] | None = "90ff181d2019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Replace the unapproved legacy Study schema; legacy rows are not retained."""
    op.drop_table("study_sessions")
    op.drop_table("room_members")
    op.drop_table("room_categories")
    op.drop_table("rooms")

    op.create_table(
        "study_rooms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("visibility", sa.String(32), nullable=False),
        sa.Column("join_policy", sa.String(32), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("invitation_code", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint("capacity > 0", name="ck_study_rooms_capacity_positive"),
        sa.CheckConstraint(
            "visibility IN ('visible', 'hidden')", name="ck_study_rooms_visibility"
        ),
        sa.CheckConstraint(
            "join_policy IN ('open', 'approval_required')",
            name="ck_study_rooms_join_policy",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived', 'soft_deleted')",
            name="ck_study_rooms_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invitation_code"),
    )
    op.create_index("ix_study_rooms_owner_id", "study_rooms", ["owner_id"])
    op.create_index("ix_study_rooms_visibility", "study_rooms", ["visibility"])
    op.create_index("ix_study_rooms_join_policy", "study_rooms", ["join_policy"])
    op.create_index("ix_study_rooms_status", "study_rooms", ["status"])

    op.create_table(
        "study_room_categories",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["room_id"], ["study_rooms.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("room_id", "category_id"),
    )
    op.create_index(
        "ix_study_room_categories_category_id",
        "study_room_categories",
        ["category_id"],
    )

    op.create_table(
        "study_room_memberships",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "role IN ('owner', 'admin', 'member')", name="ck_study_membership_role"
        ),
        sa.CheckConstraint(
            "status IN ('active', 'left')", name="ck_study_membership_status"
        ),
        sa.CheckConstraint(
            "(status = 'active' AND left_at IS NULL) OR "
            "(status = 'left' AND left_at IS NOT NULL)",
            name="ck_study_membership_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["room_id"], ["study_rooms.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("room_id", "user_id", "joined_at"),
    )
    op.create_index(
        "ix_study_room_memberships_user_id", "study_room_memberships", ["user_id"]
    )
    op.create_index(
        "ix_study_room_memberships_status", "study_room_memberships", ["status"]
    )
    op.create_index(
        "uq_study_active_membership",
        "study_room_memberships",
        ["room_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "study_room_join_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected')",
            name="ck_study_join_request_status",
        ),
        sa.CheckConstraint(
            "(status = 'pending' AND decided_at IS NULL AND decided_by IS NULL) OR "
            "(status <> 'pending' AND decided_at IS NOT NULL AND decided_by IS NOT NULL)",
            name="ck_study_join_request_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["room_id"], ["study_rooms.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_study_room_join_requests_room_id",
        "study_room_join_requests",
        ["room_id"],
    )
    op.create_index(
        "ix_study_room_join_requests_user_id",
        "study_room_join_requests",
        ["user_id"],
    )
    op.create_index(
        "ix_study_room_join_requests_status",
        "study_room_join_requests",
        ["status"],
    )
    op.create_index(
        "uq_study_pending_join_request",
        "study_room_join_requests",
        ["room_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "study_sessions_v2",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('active', 'completed')", name="ck_study_session_status"
        ),
        sa.CheckConstraint(
            "(status = 'active' AND completed_at IS NULL) OR "
            "(status = 'completed' AND completed_at IS NOT NULL)",
            name="ck_study_session_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["room_id"], ["study_rooms.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_study_sessions_v2_room_id", "study_sessions_v2", ["room_id"])
    op.create_index("ix_study_sessions_v2_user_id", "study_sessions_v2", ["user_id"])
    op.create_index(
        "ix_study_sessions_v2_started_at", "study_sessions_v2", ["started_at"]
    )
    op.create_index("ix_study_sessions_v2_status", "study_sessions_v2", ["status"])
    op.create_index(
        "uq_study_active_session_per_user",
        "study_sessions_v2",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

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
        sa.CheckConstraint(
            "threshold >= 0", name="ck_study_level_criterion_threshold"
        ),
        sa.ForeignKeyConstraint(
            ["level"], ["study_room_level_requirements.level"], ondelete="CASCADE"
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


def downgrade() -> None:
    """Restore the legacy Study table shape without restoring discarded rows."""
    op.drop_table("study_xp_grant_receipts")
    op.drop_table("study_room_contributions")
    op.drop_table("study_room_level_criteria")
    op.drop_table("study_room_level_requirements")
    op.drop_table("study_room_progressions")
    op.drop_table("study_sessions_v2")
    op.drop_table("study_room_join_requests")
    op.drop_table("study_room_memberships")
    op.drop_table("study_room_categories")
    op.drop_table("study_rooms")

    room_privacy = postgresql.ENUM(
        "PUBLIC", "PRIVATE", name="roomprivacy", create_type=False
    )
    member_role = postgresql.ENUM(
        "OWNER", "ADMIN", "MEMBER", name="roommemberrole", create_type=False
    )
    member_status = postgresql.ENUM(
        "ACTIVE", "WAITING", name="roommemberstatus", create_type=False
    )
    op.create_table(
        "rooms",
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("invite_code", sa.String(255), nullable=False),
        sa.Column("privacy", room_privacy, nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invite_code"),
    )
    op.create_table(
        "room_categories",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"]),
        sa.ForeignKeyConstraint(["room_id"], ["rooms.id"]),
        sa.PrimaryKeyConstraint("room_id", "category_id"),
    )
    op.create_table(
        "room_members",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", member_role, nullable=False),
        sa.Column("status", member_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["room_id"], ["rooms.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("room_id", "user_id"),
    )
    op.create_table(
        "study_sessions",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("started_by", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["room_id"], ["rooms.id"]),
        sa.ForeignKeyConstraint(["started_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
