"""rebuild Identity bounded-context schema

Revision ID: e7a4c2d91f10
Revises: b14f6e2a9c30
Create Date: 2026-08-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e7a4c2d91f10"
down_revision: str | Sequence[str] | None = "b14f6e2a9c30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    invalid_count = connection.scalar(
        sa.text(
            "SELECT count(*) FROM users WHERE phone_number !~ "
            "'^(09[0-9]{9}|989[0-9]{9}|\\+989[0-9]{9})$'"
        )
    )
    if invalid_count:
        raise RuntimeError(
            "Identity migration cannot normalize one or more Iranian mobile numbers"
        )

    duplicate_count = connection.scalar(
        sa.text(
            "WITH normalized AS ("
            " SELECT CASE"
            "  WHEN phone_number ~ '^09[0-9]{9}$' THEN '+98' || substring(phone_number from 2)"
            "  WHEN phone_number ~ '^989[0-9]{9}$' THEN '+' || phone_number"
            "  ELSE phone_number END AS phone"
            " FROM users"
            "), duplicates AS ("
            " SELECT phone FROM normalized GROUP BY phone HAVING count(*) > 1"
            ") SELECT count(*) FROM duplicates"
        )
    )
    if duplicate_count:
        raise RuntimeError(
            "Identity migration found phone numbers that collide after normalization"
        )

    op.add_column("users", sa.Column("role", sa.String(16), nullable=True))
    op.add_column("users", sa.Column("status", sa.String(32), nullable=True))
    op.execute("UPDATE users SET role = lower(role_name::text)")
    op.execute(
        "UPDATE users SET status = CASE WHEN is_active "
        "THEN 'active' ELSE 'pending_activation' END"
    )
    op.execute(
        "UPDATE users SET phone_number = CASE "
        "WHEN phone_number ~ '^09[0-9]{9}$' THEN '+98' || substring(phone_number from 2) "
        "WHEN phone_number ~ '^989[0-9]{9}$' THEN '+' || phone_number "
        "ELSE phone_number END"
    )
    op.alter_column("users", "role", nullable=False)
    op.alter_column("users", "status", nullable=False)
    op.alter_column(
        "users",
        "phone_number",
        existing_type=sa.String(255),
        type_=sa.String(13),
        existing_nullable=False,
    )
    op.create_check_constraint(
        "ck_identity_users_role", "users", "role IN ('admin', 'user')"
    )
    op.create_check_constraint(
        "ck_identity_users_status",
        "users",
        "status IN ('pending_activation', 'active')",
    )
    op.create_index("ix_users_status", "users", ["status"])
    op.drop_constraint("users_role_name_fkey", "users", type_="foreignkey")
    op.drop_column("users", "role_name")
    op.drop_column("users", "is_active")
    op.drop_table("roles")
    postgresql.ENUM(name="roleenum").drop(connection, checkfirst=True)


def downgrade() -> None:
    role_enum = postgresql.ENUM("ADMIN", "USER", name="roleenum")
    role_enum.create(op.get_bind(), checkfirst=True)
    role_column_enum = postgresql.ENUM(
        "ADMIN", "USER", name="roleenum", create_type=False
    )
    op.create_table(
        "roles",
        sa.Column("name", role_column_enum, nullable=False),
        sa.PrimaryKeyConstraint("name"),
    )
    op.execute("INSERT INTO roles (name) VALUES ('ADMIN'), ('USER')")
    op.add_column("users", sa.Column("role_name", role_column_enum, nullable=True))
    op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=True))
    op.execute("UPDATE users SET role_name = upper(role)::roleenum")
    op.execute("UPDATE users SET is_active = (status = 'active')")
    op.alter_column("users", "role_name", nullable=False)
    op.alter_column("users", "is_active", nullable=False)
    op.create_foreign_key(
        "users_role_name_fkey", "users", "roles", ["role_name"], ["name"]
    )
    op.drop_index("ix_users_status", table_name="users")
    op.drop_constraint("ck_identity_users_status", "users", type_="check")
    op.drop_constraint("ck_identity_users_role", "users", type_="check")
    op.drop_column("users", "status")
    op.drop_column("users", "role")
    op.alter_column(
        "users",
        "phone_number",
        existing_type=sa.String(13),
        type_=sa.String(255),
        existing_nullable=False,
    )
