"""add favorite study plans

Revision ID: b6f7c8d9e012
Revises: a4e8c2d9f731
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b6f7c8d9e012"
down_revision: str | Sequence[str] | None = "a4e8c2d9f731"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BLOCK_SEMANTICS = """
(kind = 'ACTIVITY' AND questions_block_id IS NULL
 AND details ?& ARRAY['activity_type', 'note']
 AND details - ARRAY['activity_type', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'activity_type') = 'string'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
OR (kind IN ('STUDY', 'REVIEW') AND questions_block_id IS NULL
 AND details ?& ARRAY['catalog_id', 'material', 'resource_ids', 'note']
 AND details - ARRAY['catalog_id', 'material', 'resource_ids', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'catalog_id') = 'string'
 AND jsonb_typeof(details->'material') = 'string'
 AND jsonb_typeof(details->'resource_ids') = 'array'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> ''))
 AND (details->>'material' = 'supplementary_book_lesson'
      OR jsonb_array_length(details->'resource_ids') = 0))
OR (kind = 'VIDEO' AND questions_block_id IS NULL
 AND details ?& ARRAY['catalog_id', 'instructor_ids', 'note']
 AND details - ARRAY['catalog_id', 'instructor_ids', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'catalog_id') = 'string'
 AND jsonb_typeof(details->'instructor_ids') = 'array'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
OR (kind = 'QUESTIONS' AND questions_block_id IS NULL
 AND details ?& ARRAY['catalog_id', 'question_type', 'question_mode',
                      'question_origin', 'suggested_question_count',
                      'resource_ids', 'note']
 AND details - ARRAY['catalog_id', 'question_type', 'question_mode',
                     'question_origin', 'suggested_question_count',
                     'resource_ids', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'catalog_id') = 'string'
 AND jsonb_typeof(details->'question_type') = 'string'
 AND jsonb_typeof(details->'question_mode') = 'string'
 AND jsonb_typeof(details->'question_origin') = 'string'
 AND (details->'suggested_question_count' = 'null'::jsonb OR
      (jsonb_typeof(details->'suggested_question_count') = 'number'
       AND (details->>'suggested_question_count')::bigint > 0))
 AND jsonb_typeof(details->'resource_ids') = 'array'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> ''))
 AND (details->>'question_origin' = 'supplementary_book_lesson'
      OR jsonb_array_length(details->'resource_ids') = 0))
OR (kind = 'QUESTION_REPORT' AND questions_block_id IS NOT NULL
 AND details ? 'note' AND details - 'note' = '{}'::jsonb
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
"""


def upgrade() -> None:
    op.add_column(
        "study_plan_blocks", sa.Column("questions_block_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "study_plan_blocks",
        sa.Column(
            "details",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.execute(
        "UPDATE study_plan_blocks b SET questions_block_id = r.questions_block_id FROM study_plan_question_report_blocks r WHERE r.block_id = b.id"
    )
    op.execute("""
        UPDATE study_plan_blocks b SET details = CASE
          WHEN b.kind = 'ACTIVITY' THEN jsonb_build_object(
            'activity_type', lower((SELECT a.activity_type::text FROM study_plan_activity_blocks a WHERE a.block_id = b.id)),
            'note', b.note)
          WHEN b.kind IN ('STUDY', 'REVIEW') THEN jsonb_build_object(
            'catalog_id', (SELECT l.catalog_id::text FROM study_plan_learning_blocks l WHERE l.block_id = b.id),
            'material', lower((SELECT m.material::text FROM study_plan_material_blocks m WHERE m.block_id = b.id)),
            'resource_ids', COALESCE((SELECT jsonb_agg(r.resource_id::text ORDER BY r.resource_id) FROM study_plan_material_block_resources r WHERE r.block_id = b.id), '[]'::jsonb),
            'note', b.note)
          WHEN b.kind = 'VIDEO' THEN jsonb_build_object(
            'catalog_id', (SELECT l.catalog_id::text FROM study_plan_learning_blocks l WHERE l.block_id = b.id),
            'instructor_ids', COALESCE((SELECT jsonb_agg(i.instructor_id::text ORDER BY i.instructor_id) FROM study_plan_video_block_instructors i WHERE i.block_id = b.id), '[]'::jsonb),
            'note', b.note)
          WHEN b.kind = 'QUESTIONS' THEN jsonb_build_object(
            'catalog_id', (SELECT l.catalog_id::text FROM study_plan_learning_blocks l WHERE l.block_id = b.id),
            'question_type', lower((SELECT q.question_type::text FROM study_plan_question_blocks q WHERE q.block_id = b.id)),
            'question_mode', lower((SELECT q.question_mode::text FROM study_plan_question_blocks q WHERE q.block_id = b.id)),
            'question_origin', lower((SELECT q.question_origin::text FROM study_plan_question_blocks q WHERE q.block_id = b.id)),
            'suggested_question_count', (SELECT q.suggested_question_count FROM study_plan_question_blocks q WHERE q.block_id = b.id),
            'resource_ids', COALESCE((SELECT jsonb_agg(r.resource_id::text ORDER BY r.resource_id) FROM study_plan_question_block_resources r WHERE r.block_id = b.id), '[]'::jsonb),
            'note', b.note)
          ELSE jsonb_build_object('note', b.note) END
    """)
    op.drop_constraint(
        "ck_study_plan_blocks_note_not_blank", "study_plan_blocks", type_="check"
    )
    op.drop_column("study_plan_blocks", "note")
    op.drop_constraint(
        "study_plan_activity_block_reports_block_id_fkey",
        "study_plan_activity_block_reports",
        type_="foreignkey",
    )
    op.drop_constraint(
        "study_plan_learning_block_reports_block_id_fkey",
        "study_plan_learning_block_reports",
        type_="foreignkey",
    )
    op.drop_constraint(
        "study_plan_question_results_report_block_id_fkey",
        "study_plan_question_results",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_study_activity_reports_block",
        "study_plan_activity_block_reports",
        "study_plan_blocks",
        ["block_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_study_learning_reports_block",
        "study_plan_learning_block_reports",
        "study_plan_blocks",
        ["block_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_study_question_results_block",
        "study_plan_question_results",
        "study_plan_blocks",
        ["report_block_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_study_plan_blocks_questions",
        "study_plan_blocks",
        "study_plan_blocks",
        ["questions_block_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_study_plan_blocks_questions", "study_plan_blocks", ["questions_block_id"]
    )
    op.create_check_constraint(
        "ck_study_plan_blocks_details_object",
        "study_plan_blocks",
        "jsonb_typeof(details) = 'object'",
    )
    op.create_check_constraint(
        "ck_study_plan_blocks_semantics", "study_plan_blocks", BLOCK_SEMANTICS
    )
    for table in (
        "study_plan_material_block_resources",
        "study_plan_video_block_instructors",
        "study_plan_question_block_resources",
        "study_plan_question_report_blocks",
        "study_plan_question_blocks",
        "study_plan_material_blocks",
        "study_plan_activity_blocks",
        "study_plan_learning_blocks",
    ):
        op.drop_table(table)

    op.create_table(
        "study_favorite_plan_owners",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column(
            "favorite_count", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.CheckConstraint(
            "favorite_count >= 0",
            name="ck_study_favorite_plan_owners_count_nonnegative",
        ),
        sa.PrimaryKeyConstraint("owner_id"),
    )
    op.create_table(
        "study_favorite_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "revision > 0", name="ck_study_favorite_plans_revision_positive"
        ),
        sa.CheckConstraint(
            "btrim(name) <> '' AND char_length(name) <= 100",
            name="ck_study_favorite_plans_name",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_study_favorite_plans_owner_updated",
        "study_favorite_plans",
        ["owner_id", "updated_at"],
    )
    op.create_table(
        "study_favorite_plan_todos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            postgresql.ENUM(
                "WAKE_UP", "SLEEP", "OTHER", name="todokind", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("scheduled_time", sa.Time(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "position >= 0", name="ck_study_favorite_plan_todos_position"
        ),
        sa.CheckConstraint(
            "(kind IN ('WAKE_UP', 'SLEEP') AND scheduled_time IS NOT NULL "
            "AND text IS NULL) OR "
            "(kind = 'OTHER' AND text IS NOT NULL AND btrim(text) <> '')",
            name="ck_study_favorite_plan_todos_content",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["study_favorite_plans.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id", "position", name="uq_study_favorite_plan_todos_position"
        ),
    )
    op.create_index(
        "uq_study_favorite_plan_todos_fixed_kind",
        "study_favorite_plan_todos",
        ["plan_id", "kind"],
        unique=True,
        postgresql_where=sa.text("kind IN ('WAKE_UP', 'SLEEP')"),
    )
    op.create_table(
        "study_favorite_plan_blocks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column(
            "kind",
            postgresql.ENUM(
                "ACTIVITY",
                "STUDY",
                "REVIEW",
                "VIDEO",
                "QUESTIONS",
                "QUESTION_REPORT",
                name="blockkind",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("questions_block_id", sa.Uuid(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "start_time <> end_time", name="ck_study_favorite_plan_blocks_time_order"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(details) = 'object'",
            name="ck_study_favorite_plan_blocks_details_object",
        ),
        sa.CheckConstraint(
            BLOCK_SEMANTICS, name="ck_study_favorite_plan_blocks_semantics"
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["study_favorite_plans.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["questions_block_id"],
            ["study_favorite_plan_blocks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "questions_block_id", name="uq_study_favorite_plan_blocks_questions"
        ),
        sa.UniqueConstraint(
            "plan_id", "start_time", name="uq_study_favorite_plan_blocks_start"
        ),
    )


def downgrade() -> None:
    op.drop_table("study_favorite_plan_blocks")
    op.drop_table("study_favorite_plan_todos")
    op.drop_index(
        "ix_study_favorite_plans_owner_updated", table_name="study_favorite_plans"
    )
    op.drop_table("study_favorite_plans")
    op.drop_table("study_favorite_plan_owners")

    op.add_column("study_plan_blocks", sa.Column("note", sa.Text(), nullable=True))
    op.create_table(
        "study_plan_activity_blocks",
        sa.Column("block_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "activity_type",
            postgresql.ENUM(name="activitytype", create_type=False),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
    )
    op.create_table(
        "study_plan_learning_blocks",
        sa.Column("block_id", sa.Uuid(), primary_key=True),
        sa.Column("catalog_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
    )
    op.create_table(
        "study_plan_material_blocks",
        sa.Column("block_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "material",
            postgresql.ENUM(name="studymaterial", create_type=False),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_learning_blocks.block_id"], ondelete="CASCADE"
        ),
    )
    op.create_table(
        "study_plan_question_blocks",
        sa.Column("block_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "question_type",
            postgresql.ENUM(name="questiontype", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "question_mode",
            postgresql.ENUM(name="questionmode", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "question_origin",
            postgresql.ENUM(name="questionorigin", create_type=False),
            nullable=False,
        ),
        sa.Column("suggested_question_count", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_learning_blocks.block_id"], ondelete="CASCADE"
        ),
    )
    op.create_table(
        "study_plan_material_block_resources",
        sa.Column("block_id", sa.Uuid(), primary_key=True),
        sa.Column("resource_id", sa.Uuid(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_material_blocks.block_id"], ondelete="CASCADE"
        ),
    )
    op.create_table(
        "study_plan_video_block_instructors",
        sa.Column("block_id", sa.Uuid(), primary_key=True),
        sa.Column("instructor_id", sa.Uuid(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_learning_blocks.block_id"], ondelete="CASCADE"
        ),
    )
    op.create_table(
        "study_plan_question_block_resources",
        sa.Column("block_id", sa.Uuid(), primary_key=True),
        sa.Column("resource_id", sa.Uuid(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_question_blocks.block_id"], ondelete="CASCADE"
        ),
    )
    op.create_table(
        "study_plan_question_report_blocks",
        sa.Column("block_id", sa.Uuid(), primary_key=True),
        sa.Column("questions_block_id", sa.Uuid(), nullable=False, unique=True),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["questions_block_id"],
            ["study_plan_question_blocks.block_id"],
            ondelete="CASCADE",
        ),
    )
    op.execute(
        "INSERT INTO study_plan_activity_blocks (block_id, activity_type) "
        "SELECT id, upper(details->>'activity_type')::activitytype "
        "FROM study_plan_blocks WHERE kind = 'ACTIVITY'"
    )
    op.execute(
        "INSERT INTO study_plan_learning_blocks (block_id, catalog_id) "
        "SELECT id, (details->>'catalog_id')::uuid FROM study_plan_blocks "
        "WHERE kind IN ('STUDY', 'REVIEW', 'VIDEO', 'QUESTIONS')"
    )
    op.execute(
        "INSERT INTO study_plan_material_blocks (block_id, material) "
        "SELECT id, upper(details->>'material')::studymaterial FROM study_plan_blocks "
        "WHERE kind IN ('STUDY', 'REVIEW')"
    )
    op.execute(
        "INSERT INTO study_plan_question_blocks "
        "(block_id, question_type, question_mode, question_origin, suggested_question_count) "
        "SELECT id, upper(details->>'question_type')::questiontype, "
        "upper(details->>'question_mode')::questionmode, "
        "upper(details->>'question_origin')::questionorigin, "
        "(details->>'suggested_question_count')::bigint "
        "FROM study_plan_blocks WHERE kind = 'QUESTIONS'"
    )
    op.execute(
        "INSERT INTO study_plan_material_block_resources (block_id, resource_id) SELECT b.id, value::uuid FROM study_plan_blocks b CROSS JOIN LATERAL jsonb_array_elements_text(b.details->'resource_ids') value WHERE b.kind IN ('STUDY', 'REVIEW')"
    )
    op.execute(
        "INSERT INTO study_plan_question_block_resources (block_id, resource_id) SELECT b.id, value::uuid FROM study_plan_blocks b CROSS JOIN LATERAL jsonb_array_elements_text(b.details->'resource_ids') value WHERE b.kind = 'QUESTIONS'"
    )
    op.execute(
        "INSERT INTO study_plan_video_block_instructors (block_id, instructor_id) SELECT b.id, value::uuid FROM study_plan_blocks b CROSS JOIN LATERAL jsonb_array_elements_text(b.details->'instructor_ids') value WHERE b.kind = 'VIDEO'"
    )
    op.execute(
        "INSERT INTO study_plan_question_report_blocks (block_id, questions_block_id) SELECT id, questions_block_id FROM study_plan_blocks WHERE kind = 'QUESTION_REPORT'"
    )
    op.execute("UPDATE study_plan_blocks SET note = details->>'note'")
    op.drop_constraint(
        "fk_study_activity_reports_block",
        "study_plan_activity_block_reports",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_study_learning_reports_block",
        "study_plan_learning_block_reports",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_study_question_results_block",
        "study_plan_question_results",
        type_="foreignkey",
    )
    op.create_foreign_key(
        None,
        "study_plan_activity_block_reports",
        "study_plan_activity_blocks",
        ["block_id"],
        ["block_id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        "ck_study_plan_blocks_note_not_blank",
        "study_plan_blocks",
        "note IS NULL OR btrim(note) <> ''",
    )
    op.create_foreign_key(
        None,
        "study_plan_learning_block_reports",
        "study_plan_learning_blocks",
        ["block_id"],
        ["block_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        None,
        "study_plan_question_results",
        "study_plan_question_report_blocks",
        ["report_block_id"],
        ["block_id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(
        "ck_study_plan_blocks_semantics", "study_plan_blocks", type_="check"
    )
    op.drop_constraint(
        "ck_study_plan_blocks_details_object", "study_plan_blocks", type_="check"
    )
    op.drop_constraint(
        "uq_study_plan_blocks_questions", "study_plan_blocks", type_="unique"
    )
    op.drop_constraint(
        "fk_study_plan_blocks_questions", "study_plan_blocks", type_="foreignkey"
    )
    for column in (
        "details",
        "questions_block_id",
    ):
        op.drop_column("study_plan_blocks", column)
