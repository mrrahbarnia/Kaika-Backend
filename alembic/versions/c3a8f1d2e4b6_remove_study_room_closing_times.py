"""remove study room closing times

Revision ID: c3a8f1d2e4b6
Revises: b7c4e2a91f30
Create Date: 2026-09-08 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c3a8f1d2e4b6"
down_revision: str | Sequence[str] | None = "b7c4e2a91f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("study_room_configuration_history", "closes_at")
    op.drop_column("study_rooms", "closes_at")


def downgrade() -> None:
    op.add_column(
        "study_rooms",
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "study_room_configuration_history",
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=True),
    )
