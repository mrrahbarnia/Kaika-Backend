"""add study room images

Revision ID: b7c4e2a91f30
Revises: 92d5776f1d0f
Create Date: 2026-09-08 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7c4e2a91f30"
down_revision: str | Sequence[str] | None = "92d5776f1d0f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "study_rooms",
        sa.Column("image", sa.String(length=255), nullable=False),
    )
    op.add_column(
        "study_room_configuration_history",
        sa.Column("image", sa.String(length=255), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("study_room_configuration_history", "image")
    op.drop_column("study_rooms", "image")
