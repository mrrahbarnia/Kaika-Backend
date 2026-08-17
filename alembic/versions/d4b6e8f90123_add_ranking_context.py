"""add ranking context

Revision ID: d4b6e8f90123
Revises: a1f0c3d9e742
Create Date: 2026-08-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d4b6e8f90123"
down_revision: str | Sequence[str] | None = "a1f0c3d9e742"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    leaderboard_kind = sa.Enum("OVERALL_STUDY_TIME", name="leaderboardkind")
    ranking_room_status = sa.Enum(
        "ACTIVE", "ARCHIVED", "SOFT_DELETED", name="rankingroomstatus"
    )
    ranking_membership_status = sa.Enum(
        "ACTIVE", "LEFT", name="rankingmembershipstatus"
    )

    op.create_table(
        "ranking_rooms",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("status", ranking_room_status, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "lifecycle_occurred_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("lifecycle_event_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("room_id"),
    )
    op.create_index("ix_ranking_rooms_status", "ranking_rooms", ["status"])

    op.create_table(
        "ranking_event_receipts",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("consumer_name", sa.String(255), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_id", "consumer_name"),
    )
    op.create_table(
        "ranking_leaderboards",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("kind", leaderboard_kind, nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["room_id"], ["ranking_rooms.room_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "room_id", "kind", name="uq_ranking_leaderboard_room_kind"
        ),
    )
    op.create_index(
        "ix_ranking_leaderboards_room_id", "ranking_leaderboards", ["room_id"]
    )
    op.create_table(
        "ranking_room_members",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", ranking_membership_status, nullable=False),
        sa.Column("latest_joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "membership_occurred_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column("membership_event_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["room_id"], ["ranking_rooms.room_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("room_id", "user_id"),
    )
    op.create_index(
        "ix_ranking_members_room_status",
        "ranking_room_members",
        ["room_id", "status", "user_id"],
    )
    op.create_table(
        "ranking_study_contributions",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("source_event_id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "completed_at >= started_at", name="ck_ranking_contribution_interval"
        ),
        sa.ForeignKeyConstraint(
            ["room_id"], ["ranking_rooms.room_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("session_id"),
        sa.UniqueConstraint("source_event_id"),
    )
    op.create_index(
        "ix_ranking_contributions_room_completed",
        "ranking_study_contributions",
        ["room_id", "completed_at"],
    )
    op.create_index(
        "ix_ranking_contributions_room_user",
        "ranking_study_contributions",
        ["room_id", "user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ranking_contributions_room_user",
        table_name="ranking_study_contributions",
    )
    op.drop_index(
        "ix_ranking_contributions_room_completed",
        table_name="ranking_study_contributions",
    )
    op.drop_table("ranking_study_contributions")
    op.drop_index(
        "ix_ranking_members_room_status", table_name="ranking_room_members"
    )
    op.drop_table("ranking_room_members")
    op.drop_index(
        "ix_ranking_leaderboards_room_id", table_name="ranking_leaderboards"
    )
    op.drop_table("ranking_leaderboards")
    op.drop_table("ranking_event_receipts")
    op.drop_index("ix_ranking_rooms_status", table_name="ranking_rooms")
    op.drop_table("ranking_rooms")
    sa.Enum(name="rankingmembershipstatus").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="leaderboardkind").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="rankingroomstatus").drop(op.get_bind(), checkfirst=False)
