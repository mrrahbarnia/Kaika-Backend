"""fresh project baseline

Revision ID: a1f0c3d9e742
Revises:
Create Date: 2026-08-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a1f0c3d9e742"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
    platform_role = sa.Enum("ADMIN", "USER", name="platformrole")
    account_status = sa.Enum("PENDING_ACTIVATION", "ACTIVE", name="accountstatus")
    event_preparation_status = sa.Enum(
        "PENDING", "PREPARED", "DEAD_LETTERED", name="eventpreparationstatus"
    )
    event_delivery_status = sa.Enum(
        "PENDING",
        "PROCESSING",
        "RETRY",
        "COMPLETED",
        "DEAD_LETTERED",
        name="eventhandlerdeliverystatus",
    )
    taxonomy_status = sa.Enum("ACTIVE", "ARCHIVED", name="categorystatus")
    room_visibility = sa.Enum("VISIBLE", "HIDDEN", name="roomvisibility")
    room_join_policy = sa.Enum("OPEN", "APPROVAL_REQUIRED", name="roomjoinpolicy")
    room_status = sa.Enum("ACTIVE", "ARCHIVED", "SOFT_DELETED", name="roomstatus")
    membership_role = sa.Enum("OWNER", "ADMIN", "MEMBER", name="membershiprole")
    membership_status = sa.Enum("ACTIVE", "LEFT", name="membershipstatus")
    join_request_status = sa.Enum(
        "PENDING", "ACCEPTED", "REJECTED", name="joinrequeststatus"
    )
    session_status = sa.Enum("ACTIVE", "COMPLETED", name="studysessionstatus")

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("phone_number", sa.String(13), nullable=False),
        sa.Column("last_name", sa.String(255), nullable=False),
        sa.Column("first_name", sa.String(255), nullable=False),
        sa.Column("role", platform_role, nullable=False),
        sa.Column("status", account_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("phone_number"),
    )
    op.create_index("ix_users_status", "users", ["status"])

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(500), nullable=False),
        sa.Column("preparation_status", event_preparation_status, nullable=False),
        sa.Column("preparation_error", sa.Text(), nullable=True),
        sa.Column("preparation_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(preparation_status = 'DEAD_LETTERED' AND preparation_error IS NOT NULL "
            "AND preparation_error_at IS NOT NULL) OR "
            "(preparation_status <> 'DEAD_LETTERED' AND preparation_error IS NULL "
            "AND preparation_error_at IS NULL)",
            name="ck_outbox_preparation_error_state",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_outbox_events_pending_preparation",
        "outbox_events",
        ["updated_at", "id"],
        postgresql_where=sa.text("preparation_status = 'PENDING'"),
    )
    op.create_table(
        "event_handler_deliveries",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column("handler_name", sa.String(500), nullable=False),
        sa.Column("status", event_delivery_status, nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("attempt_count >= 0", name="ck_delivery_attempt_count"),
        sa.ForeignKeyConstraint(["event_id"], ["outbox_events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "event_id", "handler_name", name="uq_delivery_event_handler"
        ),
    )
    op.create_index(
        "ix_event_handler_deliveries_available",
        "event_handler_deliveries",
        ["next_attempt_at", "id"],
        postgresql_where=sa.text("status IN ('PENDING', 'RETRY')"),
    )
    op.create_index(
        "ix_event_handler_deliveries_expired_processing",
        "event_handler_deliveries",
        ["updated_at", "id"],
        postgresql_where=sa.text("status = 'PROCESSING'"),
    )

    op.create_table(
        "taxonomy_categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("normalized_name", sa.String(255), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("status", taxonomy_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND archived_at IS NULL) OR "
            "(status = 'ARCHIVED' AND archived_at IS NOT NULL)",
            name="ck_taxonomy_category_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["taxonomy_categories.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_taxonomy_categories_parent_id", "taxonomy_categories", ["parent_id"]
    )
    op.create_index("ix_taxonomy_categories_status", "taxonomy_categories", ["status"])
    op.create_index(
        "uq_taxonomy_category_sibling_name",
        "taxonomy_categories",
        ["parent_id", "normalized_name"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )

    op.create_table(
        "study_rooms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("visibility", room_visibility, nullable=False),
        sa.Column("join_policy", room_join_policy, nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=True),
        sa.Column("invitation_code", sa.String(255), nullable=False),
        sa.Column("status", room_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.Uuid(), nullable=True),
        sa.Column("configuration_version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "capacity IS NULL OR capacity > 0",
            name="ck_study_rooms_capacity_positive",
        ),
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND archived_at IS NULL AND deleted_at IS NULL "
            "AND deleted_by IS NULL) OR "
            "(status = 'ARCHIVED' AND archived_at IS NOT NULL "
            "AND deleted_at IS NULL AND deleted_by IS NULL) OR "
            "(status = 'SOFT_DELETED' AND deleted_at IS NOT NULL "
            "AND deleted_by IS NOT NULL)",
            name="ck_study_rooms_lifecycle",
        ),
        sa.CheckConstraint(
            "configuration_version > 0",
            name="ck_study_rooms_configuration_version_positive",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invitation_code"),
    )
    op.create_index("ix_study_rooms_owner_id", "study_rooms", ["owner_id"])
    op.create_index("ix_study_rooms_visibility", "study_rooms", ["visibility"])
    op.create_index("ix_study_rooms_join_policy", "study_rooms", ["join_policy"])
    op.create_index("ix_study_rooms_status", "study_rooms", ["status"])
    op.create_index(
        "ix_study_rooms_discovery",
        "study_rooms",
        [sa.text("created_at DESC"), sa.text("id DESC")],
        postgresql_where=sa.text("status = 'ACTIVE' AND visibility = 'VISIBLE'"),
    )
    op.create_index(
        "ix_study_rooms_name_trgm",
        "study_rooms",
        ["name"],
        postgresql_using="gin",
        postgresql_ops={"name": "gin_trgm_ops"},
    )
    op.create_table(
        "study_room_configuration_history",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("visibility", room_visibility, nullable=False),
        sa.Column("join_policy", room_join_policy, nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=True),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "revision > 0",
            name="ck_study_room_configuration_history_revision_positive",
        ),
        sa.CheckConstraint(
            "capacity IS NULL OR capacity > 0",
            name="ck_study_room_configuration_history_capacity_positive",
        ),
        sa.ForeignKeyConstraint(["room_id"], ["study_rooms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("room_id", "revision"),
    )
    op.create_table(
        "study_room_categories",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["room_id"], ["study_rooms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("room_id", "category_id"),
    )
    op.create_index(
        "ix_study_room_categories_category_room",
        "study_room_categories",
        ["category_id", "room_id"],
    )
    op.create_table(
        "study_room_memberships",
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("role", membership_role, nullable=False),
        sa.Column("status", membership_status, nullable=False),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND left_at IS NULL) OR "
            "(status = 'LEFT' AND left_at IS NOT NULL)",
            name="ck_study_membership_lifecycle",
        ),
        sa.ForeignKeyConstraint(["room_id"], ["study_rooms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("room_id", "user_id", "joined_at"),
    )
    op.create_index(
        "ix_study_room_memberships_user_id",
        "study_room_memberships",
        ["user_id"],
    )
    op.create_index(
        "ix_study_room_memberships_status",
        "study_room_memberships",
        ["status"],
    )
    op.create_index(
        "uq_study_active_membership",
        "study_room_memberships",
        ["room_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "ix_study_active_membership_page",
        "study_room_memberships",
        ["room_id", "joined_at", "user_id"],
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_table(
        "study_room_join_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", join_request_status, nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "(status = 'PENDING' AND decided_at IS NULL AND decided_by IS NULL) OR "
            "(status <> 'PENDING' AND decided_at IS NOT NULL AND decided_by IS NOT NULL)",
            name="ck_study_join_request_lifecycle",
        ),
        sa.ForeignKeyConstraint(["room_id"], ["study_rooms.id"], ondelete="CASCADE"),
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
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_index(
        "ix_study_pending_request_page",
        "study_room_join_requests",
        ["room_id", "requested_at", "id"],
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_table(
        "study_sessions_v2",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", session_status, nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND completed_at IS NULL) OR "
            "(status = 'COMPLETED' AND completed_at IS NOT NULL)",
            name="ck_study_session_lifecycle",
        ),
        sa.ForeignKeyConstraint(["room_id"], ["study_rooms.id"], ondelete="RESTRICT"),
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
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "ix_study_user_session_page",
        "study_sessions_v2",
        ["user_id", sa.text("started_at DESC"), sa.text("id DESC")],
    )
    op.create_table(
        "study_session_reflections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("lesson_key", sa.String(64), nullable=False),
        sa.Column("lesson_context", sa.String(320), nullable=False),
        sa.Column("custom_lesson", sa.String(255), nullable=True),
        sa.Column("question_key", sa.String(64), nullable=False),
        sa.Column("answer_key", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(answer_key IS NULL AND answered_at IS NULL) OR "
            "(answer_key IS NOT NULL AND answered_at IS NOT NULL)",
            name="ck_study_session_reflection_answer_lifecycle",
        ),
        sa.CheckConstraint(
            "(lesson_key = 'other' AND custom_lesson IS NOT NULL) OR "
            "(lesson_key <> 'other' AND custom_lesson IS NULL)",
            name="ck_study_session_reflection_custom_lesson",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["study_sessions_v2.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id"),
    )
    op.create_index(
        "ix_study_session_reflections_user_id",
        "study_session_reflections",
        ["user_id"],
    )
    op.create_index(
        "ix_study_reflection_question_balance",
        "study_session_reflections",
        ["user_id", "lesson_context", "question_key"],
    )
    op.create_table(
        "study_session_reflection_subjects",
        sa.Column("reflection_id", sa.Uuid(), nullable=False),
        sa.Column("subject_key", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(
            ["reflection_id"],
            ["study_session_reflections.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("reflection_id", "subject_key"),
    )

    _create_gamification_tables()


def _create_gamification_tables() -> None:
    achievement_code = sa.Enum("CONSISTENCY", name="achievementcode")
    rest_status = sa.Enum("SCHEDULED", "ACTIVE", "COMPLETED", name="reststatus")
    recovery_challenge_code = sa.Enum(
        "THREE_TWO_HOUR_SESSIONS", name="recoverychallengecode"
    )
    recovery_status = sa.Enum(
        "OFFERED", "ACTIVE", "COMPLETED", "EXPIRED", name="recoverystatus"
    )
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
        sa.CheckConstraint(
            "total_xp_half_units >= 0", name="ck_gamification_xp_nonnegative"
        ),
        sa.CheckConstraint("level >= 1", name="ck_gamification_level_positive"),
        sa.CheckConstraint(
            "streak_days >= 0", name="ck_gamification_streak_nonnegative"
        ),
        sa.CheckConstraint(
            "frozen_days >= 0", name="ck_gamification_frozen_nonnegative"
        ),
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
        sa.CheckConstraint(
            "amount_half_units > 0", name="ck_gamification_xp_amount_positive"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_key"),
    )
    op.create_index(
        "ix_gamification_xp_transactions_user_id",
        "gamification_xp_transactions",
        ["user_id"],
    )
    op.create_index(
        "ix_gamification_xp_transactions_occurred_at",
        "gamification_xp_transactions",
        ["occurred_at"],
    )
    op.create_table(
        "gamification_daily_activity",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("activity_date", sa.Date(), nullable=False),
        sa.Column("studied_seconds", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "studied_seconds >= 0", name="ck_gamification_daily_seconds"
        ),
        sa.PrimaryKeyConstraint("user_id", "activity_date"),
    )
    op.create_table(
        "gamification_achievements",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("achievement_code", achievement_code, nullable=False),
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
        sa.Column("status", rest_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("end_date >= start_date", name="ck_gamification_rest_dates"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gamification_rests_user_id", "gamification_rests", ["user_id"])
    op.create_index("ix_gamification_rests_status", "gamification_rests", ["status"])
    op.create_index(
        "uq_gamification_open_rest",
        "gamification_rests",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('SCHEDULED', 'ACTIVE')"),
    )
    op.create_table(
        "gamification_recoveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("challenge_code", recovery_challenge_code, nullable=False),
        sa.Column("status", recovery_status, nullable=False),
        sa.Column("recoverable_streak", sa.Integer(), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("offered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accept_by", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("complete_by", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "recoverable_streak > 0", name="ck_gamification_recoverable_streak"
        ),
        sa.CheckConstraint(
            "progress >= 0 AND progress <= 3", name="ck_gamification_recovery_progress"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_gamification_recoveries_user_id", "gamification_recoveries", ["user_id"]
    )
    op.create_index(
        "ix_gamification_recoveries_status", "gamification_recoveries", ["status"]
    )
    op.create_index(
        "uq_gamification_open_recovery",
        "gamification_recoveries",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('OFFERED', 'ACTIVE')"),
    )
    op.create_table(
        "gamification_recovery_sessions",
        sa.Column("challenge_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["challenge_id"], ["gamification_recoveries.id"], ondelete="CASCADE"
        ),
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
    for table_name in (
        "gamification_event_receipts",
        "gamification_recovery_sessions",
        "gamification_recoveries",
        "gamification_rests",
        "gamification_achievements",
        "gamification_daily_activity",
        "gamification_xp_transactions",
        "gamification_profiles",
        "study_session_reflection_subjects",
        "study_session_reflections",
        "study_sessions_v2",
        "study_room_join_requests",
        "study_room_memberships",
        "study_room_categories",
        "study_room_configuration_history",
        "study_rooms",
        "taxonomy_categories",
        "event_handler_deliveries",
        "outbox_events",
        "users",
    ):
        op.drop_table(table_name)

    connection = op.get_bind()
    for enum_name in (
        "recoverystatus",
        "recoverychallengecode",
        "reststatus",
        "achievementcode",
        "studysessionstatus",
        "joinrequeststatus",
        "membershipstatus",
        "membershiprole",
        "roomstatus",
        "roomjoinpolicy",
        "roomvisibility",
        "categorystatus",
        "eventhandlerdeliverystatus",
        "eventpreparationstatus",
        "accountstatus",
        "platformrole",
    ):
        postgresql.ENUM(name=enum_name).drop(connection, checkfirst=True)

    op.execute(sa.text("DROP EXTENSION IF EXISTS pg_trgm"))
