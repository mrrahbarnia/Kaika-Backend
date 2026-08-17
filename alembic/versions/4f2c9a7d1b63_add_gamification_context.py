"""add Gamification bounded-context schema

Revision ID: 4f2c9a7d1b63
Revises: e7a4c2d91f10
Create Date: 2026-08-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "4f2c9a7d1b63"
down_revision: str | Sequence[str] | None = "e7a4c2d91f10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "gamification_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("total_xp_half_units", sa.BigInteger(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("streak_days", sa.Integer(), nullable=False),
        sa.Column("frozen_days", sa.Integer(), nullable=False),
        sa.Column("last_finalized_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("total_xp_half_units >= 0", name="ck_gamification_xp_nonnegative"),
        sa.CheckConstraint("level >= 1", name="ck_gamification_level_positive"),
        sa.CheckConstraint("streak_days >= 0", name="ck_gamification_streak_nonnegative"),
        sa.CheckConstraint("frozen_days >= 0", name="ck_gamification_frozen_nonnegative"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "gamification_xp_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("amount_half_units", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("source_key", sa.String(255), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_half_units > 0", name="ck_gamification_xp_amount_positive"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_key"),
    )
    op.create_index("ix_gamification_xp_transactions_user_id", "gamification_xp_transactions", ["user_id"])
    op.create_index("ix_gamification_xp_transactions_occurred_at", "gamification_xp_transactions", ["occurred_at"])
    op.create_table(
        "gamification_daily_activity",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("activity_date", sa.Date(), nullable=False),
        sa.Column("studied_seconds", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("studied_seconds >= 0", name="ck_gamification_daily_seconds"),
        sa.PrimaryKeyConstraint("user_id", "activity_date"),
    )
    op.create_table(
        "gamification_achievements",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("achievement_code", sa.String(64), nullable=False),
        sa.Column("achievement_level", sa.Integer(), nullable=False),
        sa.Column("earned_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "achievement_code", "achievement_level"),
    )
    op.create_table(
        "gamification_rests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("end_date >= start_date", name="ck_gamification_rest_dates"),
        sa.CheckConstraint("status IN ('scheduled', 'active', 'completed')", name="ck_gamification_rest_status"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gamification_rests_user_id", "gamification_rests", ["user_id"])
    op.create_index("ix_gamification_rests_status", "gamification_rests", ["status"])
    op.create_index(
        "uq_gamification_open_rest",
        "gamification_rests",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('scheduled', 'active')"),
    )
    op.create_table(
        "gamification_recoveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("challenge_code", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("recoverable_streak", sa.Integer(), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("offered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accept_by", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("complete_by", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("recoverable_streak > 0", name="ck_gamification_recoverable_streak"),
        sa.CheckConstraint("progress >= 0 AND progress <= 3", name="ck_gamification_recovery_progress"),
        sa.CheckConstraint("status IN ('offered', 'active', 'completed', 'expired')", name="ck_gamification_recovery_status"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gamification_recoveries_user_id", "gamification_recoveries", ["user_id"])
    op.create_index("ix_gamification_recoveries_status", "gamification_recoveries", ["status"])
    op.create_index(
        "uq_gamification_open_recovery",
        "gamification_recoveries",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('offered', 'active')"),
    )
    op.create_table(
        "gamification_recovery_sessions",
        sa.Column("challenge_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["challenge_id"], ["gamification_recoveries.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("challenge_id", "session_id"),
    )
    op.create_table(
        "gamification_event_receipts",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("handler_name", sa.String(255), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_id", "handler_name"),
    )


def downgrade() -> None:
    op.drop_table("gamification_event_receipts")
    op.drop_table("gamification_recovery_sessions")
    op.drop_index("uq_gamification_open_recovery", table_name="gamification_recoveries")
    op.drop_index("ix_gamification_recoveries_status", table_name="gamification_recoveries")
    op.drop_index("ix_gamification_recoveries_user_id", table_name="gamification_recoveries")
    op.drop_table("gamification_recoveries")
    op.drop_index("uq_gamification_open_rest", table_name="gamification_rests")
    op.drop_index("ix_gamification_rests_status", table_name="gamification_rests")
    op.drop_index("ix_gamification_rests_user_id", table_name="gamification_rests")
    op.drop_table("gamification_rests")
    op.drop_table("gamification_achievements")
    op.drop_table("gamification_daily_activity")
    op.drop_index("ix_gamification_xp_transactions_occurred_at", table_name="gamification_xp_transactions")
    op.drop_index("ix_gamification_xp_transactions_user_id", table_name="gamification_xp_transactions")
    op.drop_table("gamification_xp_transactions")
    op.drop_table("gamification_profiles")

