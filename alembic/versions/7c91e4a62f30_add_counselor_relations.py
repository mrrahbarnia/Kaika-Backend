"""add counselor relations

Revision ID: 7c91e4a62f30
Revises: 2d4b8f6a9c10
Create Date: 2026-08-25 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "7c91e4a62f30"
down_revision: str | Sequence[str] | None = "2d4b8f6a9c10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "counselor_relation_students",
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_counselor_id", sa.Uuid(), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(assigned_counselor_id IS NULL AND assigned_at IS NULL) OR "
            "(assigned_counselor_id IS NOT NULL AND assigned_at IS NOT NULL)",
            name="ck_counselor_relation_students_assignment_complete",
        ),
        sa.PrimaryKeyConstraint("student_id"),
    )
    op.create_index(
        "ix_counselor_relation_students_counselor",
        "counselor_relation_students",
        [
            "assigned_counselor_id",
            sa.text("assigned_at DESC"),
            sa.text("student_id DESC"),
        ],
        unique=False,
        postgresql_where=sa.text("assigned_counselor_id IS NOT NULL"),
    )
    op.create_table(
        "counselor_relation_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("counselor_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "ACCEPTED",
                "REJECTED",
                "CANCELLED",
                name="invitationstatus",
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'PENDING' AND decided_at IS NULL) OR "
            "(status <> 'PENDING' AND decided_at IS NOT NULL)",
            name="ck_counselor_relation_invitations_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"],
            ["counselor_relation_students.student_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_counselor_relation_pending_pair",
        "counselor_relation_invitations",
        ["counselor_id", "student_id"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_index(
        "uq_counselor_relation_accepted_student",
        "counselor_relation_invitations",
        ["student_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACCEPTED'"),
    )
    op.create_index(
        "ix_counselor_relation_sent_pending",
        "counselor_relation_invitations",
        ["counselor_id", sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_index(
        "ix_counselor_relation_received_pending",
        "counselor_relation_invitations",
        ["student_id", sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
        postgresql_where=sa.text("status = 'PENDING'"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_counselor_relation_received_pending",
        table_name="counselor_relation_invitations",
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.drop_index(
        "ix_counselor_relation_sent_pending",
        table_name="counselor_relation_invitations",
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.drop_index(
        "uq_counselor_relation_accepted_student",
        table_name="counselor_relation_invitations",
        postgresql_where=sa.text("status = 'ACCEPTED'"),
    )
    op.drop_index(
        "uq_counselor_relation_pending_pair",
        table_name="counselor_relation_invitations",
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.drop_table("counselor_relation_invitations")
    op.execute(sa.text("DROP TYPE invitationstatus"))
    op.drop_index(
        "ix_counselor_relation_students_counselor",
        table_name="counselor_relation_students",
        postgresql_where=sa.text("assigned_counselor_id IS NOT NULL"),
    )
    op.drop_table("counselor_relation_students")
