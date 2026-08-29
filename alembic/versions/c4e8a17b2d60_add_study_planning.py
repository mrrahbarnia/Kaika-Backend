"""add study planning

Revision ID: c4e8a17b2d60
Revises: 91a3c4d5e6f7
Create Date: 2026-08-27 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c4e8a17b2d60"
down_revision: str | Sequence[str] | None = "91a3c4d5e6f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "study_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column(
            "source",
            sa.Enum("SELF", "COUNSELOR", name="plansource"),
            nullable=False,
        ),
        sa.Column("creator_id", sa.Uuid(), nullable=False),
        sa.Column("plan_date", sa.Date(), nullable=False),
        sa.Column("wake_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sleep_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(source = 'SELF' AND creator_id = student_id) OR "
            "(source = 'COUNSELOR' AND creator_id <> student_id)",
            name="ck_study_plans_authorship",
        ),
        sa.CheckConstraint(
            "wake_at < sleep_at", name="ck_study_plans_awake_window"
        ),
        sa.CheckConstraint("revision > 0", name="ck_study_plans_revision_positive"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "student_id",
            "plan_date",
            "source",
            name="uq_study_plans_student_date_source",
        ),
    )
    op.create_index(
        "ix_study_plans_student_date",
        "study_plans",
        ["student_id", "plan_date"],
    )
    op.create_index(
        "ix_study_plans_creator_date",
        "study_plans",
        ["creator_id", "plan_date"],
    )
    op.create_table(
        "study_plan_blocks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "kind", sa.Enum("ACTIVITY", "STUDY", name="blockkind"), nullable=False
        ),
        sa.CheckConstraint(
            "starts_at < ends_at", name="ck_study_plan_blocks_time_order"
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["study_plans.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id", "starts_at", name="uq_study_plan_blocks_plan_start"
        ),
    )
    op.create_index(
        "ix_study_plan_blocks_plan_time",
        "study_plan_blocks",
        ["plan_id", "starts_at"],
    )
    op.create_table(
        "study_plan_activity_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column(
            "activity_type",
            sa.Enum("SCHOOL", "CLASS", "MEAL", "REST", "OTHER", name="activitytype"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "activity_type = 'OTHER' OR note IS NULL",
            name="ck_study_plan_activity_blocks_note",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_study_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_id", sa.Uuid(), nullable=False),
        sa.Column(
            "study_method",
            sa.Enum("STUDY", "REVIEW", "VIDEO", "QUESTIONS", name="studymethod"),
            nullable=False,
        ),
        sa.Column(
            "study_material",
            sa.Enum(
                "TEXTBOOK",
                "SUPPLEMENTARY_BOOK_LESSON",
                "CLASS_NOTES",
                name="studymaterial",
            ),
            nullable=True,
        ),
        sa.Column(
            "question_type",
            sa.Enum("MULTIPLE_CHOICE", "DESCRIPTIVE", name="questiontype"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "(study_method IN ('STUDY', 'REVIEW') AND study_material IS NOT NULL "
            "AND question_type IS NULL) OR "
            "(study_method = 'QUESTIONS' AND study_material IS NULL "
            "AND question_type IS NOT NULL) OR "
            "(study_method = 'VIDEO' AND study_material IS NULL AND question_type IS NULL)",
            name="ck_study_plan_study_blocks_subtype",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.add_column(
        "study_sessions_v2",
        sa.Column("plan_block_id", sa.Uuid(), nullable=True),
    )
    op.create_index(
        "ix_study_sessions_v2_plan_block_id",
        "study_sessions_v2",
        ["plan_block_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_study_sessions_v2_plan_block_id", table_name="study_sessions_v2"
    )
    op.drop_column("study_sessions_v2", "plan_block_id")
    op.drop_table("study_plan_study_blocks")
    op.execute(sa.text("DROP TYPE questiontype"))
    op.execute(sa.text("DROP TYPE studymaterial"))
    op.execute(sa.text("DROP TYPE studymethod"))
    op.drop_table("study_plan_activity_blocks")
    op.execute(sa.text("DROP TYPE activitytype"))
    op.drop_index("ix_study_plan_blocks_plan_time", table_name="study_plan_blocks")
    op.drop_table("study_plan_blocks")
    op.execute(sa.text("DROP TYPE blockkind"))
    op.drop_index("ix_study_plans_creator_date", table_name="study_plans")
    op.drop_index("ix_study_plans_student_date", table_name="study_plans")
    op.drop_table("study_plans")
    op.execute(sa.text("DROP TYPE plansource"))
