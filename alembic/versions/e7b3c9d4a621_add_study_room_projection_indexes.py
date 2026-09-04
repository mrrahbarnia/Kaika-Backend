"""add Study room projection indexes

Revision ID: e7b3c9d4a621
Revises: d3a7f5c91e24
Create Date: 2026-09-04 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7b3c9d4a621"
down_revision: str | Sequence[str] | None = "d3a7f5c91e24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_study_active_membership_user_room",
            "study_room_memberships",
            ["user_id", "room_id"],
            unique=False,
            postgresql_where=sa.text("status = 'ACTIVE'"),
            postgresql_concurrently=True,
        )
        op.create_index(
            "ix_study_active_session_room_user",
            "study_sessions_v2",
            ["room_id", "user_id"],
            unique=False,
            postgresql_where=sa.text("status = 'ACTIVE'"),
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_study_active_session_room_user",
            table_name="study_sessions_v2",
            postgresql_concurrently=True,
        )
        op.drop_index(
            "ix_study_active_membership_user_room",
            table_name="study_room_memberships",
            postgresql_concurrently=True,
        )
