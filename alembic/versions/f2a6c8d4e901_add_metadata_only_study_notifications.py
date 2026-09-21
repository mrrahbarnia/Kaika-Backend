"""add metadata-only study notifications with extensible kind storage

Revision ID: f2a6c8d4e901
Revises: c7d9e1f3a524
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f2a6c8d4e901"
down_revision: str | Sequence[str] | None = "c7d9e1f3a524"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE notification_messages ALTER COLUMN kind "
        "TYPE VARCHAR(100) USING kind::text"
    )
    op.execute("DROP TYPE notificationkind")

    op.drop_constraint(
        "notification_messages_source_event_id_key",
        "notification_messages",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_notification_source_recipient",
        "notification_messages",
        ["source_event_id", "recipient_id"],
    )
    op.alter_column("notification_messages", "title", nullable=True)
    op.alter_column("notification_messages", "body", nullable=True)
    op.drop_constraint(
        "ck_notification_message_origin",
        "notification_messages",
        type_="check",
    )
    op.create_check_constraint(
        "ck_notification_message_origin",
        "notification_messages",
        "(origin = 'AUTOMATED' AND recipient_id IS NOT NULL "
        "AND source_event_id IS NOT NULL AND "
        "((title IS NULL AND body IS NULL) OR "
        "(title IS NOT NULL AND body IS NOT NULL))) OR "
        "(origin = 'ADMIN' AND recipient_id IS NULL "
        "AND source_event_id IS NULL AND title IS NOT NULL "
        "AND body IS NOT NULL)",
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM notification_messages "
        "WHERE kind IN ("
        "'STUDY_ROOM_JOIN_REQUESTED', "
        "'STUDY_ROOM_JOIN_REQUEST_REJECTED', "
        "'STUDY_ROOM_JOIN_REQUEST_REJECTED_BY_ADMIN')"
    )
    op.drop_constraint(
        "uq_notification_source_recipient",
        "notification_messages",
        type_="unique",
    )
    op.create_unique_constraint(
        "notification_messages_source_event_id_key",
        "notification_messages",
        ["source_event_id"],
    )
    op.execute(
        "UPDATE notification_messages SET "
        "title = COALESCE(title, 'اعلان'), "
        "body = COALESCE(body, 'جزئیات اعلان در برنامه نمایش داده می‌شود.')"
    )
    op.drop_constraint(
        "ck_notification_message_origin",
        "notification_messages",
        type_="check",
    )
    op.create_check_constraint(
        "ck_notification_message_origin",
        "notification_messages",
        "(origin = 'AUTOMATED' AND recipient_id IS NOT NULL "
        "AND source_event_id IS NOT NULL) OR "
        "(origin = 'ADMIN' AND recipient_id IS NULL "
        "AND source_event_id IS NULL)",
    )
    op.alter_column("notification_messages", "body", nullable=False)
    op.alter_column("notification_messages", "title", nullable=False)

    op.execute(
        "CREATE TYPE notificationkind AS ENUM ("
        "'ACHIEVEMENT_EARNED', "
        "'FROZEN_DAYS_REFILLED', "
        "'COUNSELOR_INVITATION_RECEIVED', "
        "'COUNSELOR_INVITATION_ANSWERED', "
        "'ADMIN_BROADCAST')"
    )
    op.execute(
        "ALTER TABLE notification_messages ALTER COLUMN kind "
        "TYPE notificationkind USING kind::text::notificationkind"
    )
