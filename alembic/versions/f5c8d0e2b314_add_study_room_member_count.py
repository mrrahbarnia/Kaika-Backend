"""add current study room member count

Revision ID: f5c8d0e2b314
Revises: e4b7c9d1a203
Create Date: 2026-09-12 00:00:01.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f5c8d0e2b314"
down_revision: str | Sequence[str] | None = "e4b7c9d1a203"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "study_rooms",
        sa.Column(
            "member_count",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
    op.execute(
        "UPDATE study_rooms AS room "
        "SET member_count = ("
        "SELECT count(*) FROM study_room_memberships AS membership "
        "WHERE membership.room_id = room.id AND membership.status = 'ACTIVE'"
        ")"
    )
    op.create_check_constraint(
        "ck_study_rooms_member_count",
        "study_rooms",
        "member_count >= 0 AND (capacity IS NULL OR member_count <= capacity)",
    )
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_study_rooms_discovery_member_count",
            "study_rooms",
            [
                sa.text("member_count DESC"),
                sa.text("created_at DESC"),
                sa.text("id DESC"),
            ],
            unique=False,
            postgresql_where=sa.text(
                "status = 'ACTIVE' AND visibility = 'VISIBLE'"
            ),
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_study_rooms_discovery_member_count",
            table_name="study_rooms",
            postgresql_concurrently=True,
        )
    op.drop_constraint(
        "ck_study_rooms_member_count", "study_rooms", type_="check"
    )
    op.drop_column("study_rooms", "member_count")
