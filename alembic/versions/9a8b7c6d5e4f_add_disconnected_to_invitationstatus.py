"""add_disconnected_to_invitationstatus

Revision ID: 9a8b7c6d5e4f
Revises: 77ba59b5ae58
Create Date: 2026-10-13 11:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9a8b7c6d5e4f"
down_revision: str | Sequence[str] | None = "77ba59b5ae58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE invitationstatus ADD VALUE 'DISCONNECTED';")


def downgrade() -> None:
    pass
