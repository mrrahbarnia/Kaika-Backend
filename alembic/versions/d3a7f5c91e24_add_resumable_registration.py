"""add resumable identity registration

Revision ID: d3a7f5c91e24
Revises: f2b8c1d49a70
Create Date: 2026-09-03 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d3a7f5c91e24"
down_revision: str | Sequence[str] | None = "f2b8c1d49a70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            sa.text(
                "ALTER TYPE accountstatus ADD VALUE IF NOT EXISTS "
                "'PROFILE_COMPLETION_PENDING' AFTER 'PENDING_ACTIVATION'"
            )
        )
    op.add_column(
        "identity_accounts",
        sa.Column("pending_password_hash", sa.String(length=255), nullable=True),
    )
    op.alter_column(
        "identity_accounts",
        "role",
        existing_type=sa.Enum(name="platformrole"),
        nullable=True,
    )
    op.create_check_constraint(
        "ck_identity_accounts_registration_role",
        "identity_accounts",
        "(status != 'ACTIVE' OR role IS NOT NULL) AND "
        "(status != 'PROFILE_COMPLETION_PENDING' OR role IS NULL)",
    )
    op.add_column(
        "identity_profiles",
        sa.Column("avatar", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "identity_profiles",
        sa.Column("education_level", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "identity_profiles",
        sa.Column("grade_level", sa.String(length=100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("identity_profiles", "grade_level")
    op.drop_column("identity_profiles", "education_level")
    op.drop_column("identity_profiles", "avatar")
    op.drop_constraint(
        "ck_identity_accounts_registration_role",
        "identity_accounts",
        type_="check",
    )
    op.execute(sa.text("DELETE FROM identity_accounts WHERE role IS NULL"))
    op.alter_column(
        "identity_accounts",
        "role",
        existing_type=sa.Enum(name="platformrole"),
        nullable=False,
    )
    op.drop_column("identity_accounts", "pending_password_hash")
    op.execute(
        sa.text(
            "ALTER TYPE accountstatus RENAME TO accountstatus_with_registration"
        )
    )
    op.execute(
        sa.text("CREATE TYPE accountstatus AS ENUM ('PENDING_ACTIVATION', 'ACTIVE')")
    )
    op.execute(
        sa.text(
            "ALTER TABLE identity_accounts ALTER COLUMN status TYPE accountstatus "
            "USING status::text::accountstatus"
        )
    )
    op.execute(sa.text("DROP TYPE accountstatus_with_registration"))
