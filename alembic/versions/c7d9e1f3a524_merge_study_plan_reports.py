"""merge study plan reports into todo and block rows

Revision ID: c7d9e1f3a524
Revises: b6f7c8d9e012
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c7d9e1f3a524"
down_revision: str | Sequence[str] | None = "b6f7c8d9e012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BLOCK_DETAILS = """
(kind = 'ACTIVITY'
 AND details ?& ARRAY['activity_type', 'note']
 AND details - ARRAY['activity_type', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'activity_type') = 'string'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
OR (kind IN ('STUDY', 'REVIEW')
 AND details ?& ARRAY['catalog_id', 'material', 'resource_ids', 'note']
 AND details - ARRAY['catalog_id', 'material', 'resource_ids', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'catalog_id') = 'string'
 AND jsonb_typeof(details->'material') = 'string'
 AND jsonb_typeof(details->'resource_ids') = 'array'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> ''))
 AND (details->>'material' = 'supplementary_book_lesson'
      OR jsonb_array_length(details->'resource_ids') = 0))
OR (kind = 'VIDEO'
 AND details ?& ARRAY['catalog_id', 'instructor_ids', 'note']
 AND details - ARRAY['catalog_id', 'instructor_ids', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'catalog_id') = 'string'
 AND jsonb_typeof(details->'instructor_ids') = 'array'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
OR (kind = 'QUESTIONS'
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
"""

COMPLETION_REPORT = """
report IS NULL OR
(jsonb_typeof(report) = 'object'
 AND report ?& ARRAY['completed', 'note', 'created_at', 'updated_at']
 AND report - ARRAY['completed', 'note', 'created_at', 'updated_at'] = '{}'::jsonb
 AND jsonb_typeof(report->'completed') = 'boolean'
 AND (report->'note' = 'null'::jsonb OR
      (jsonb_typeof(report->'note') = 'string' AND btrim(report->>'note') <> ''))
 AND jsonb_typeof(report->'created_at') = 'string'
 AND jsonb_typeof(report->'updated_at') = 'string')
"""

LEARNING_REPORT = """
jsonb_typeof({value}) = 'object'
 AND {value} ?& ARRAY['note', 'incomplete_reason',
                       'incomplete_reason_other_note', 'created_at', 'updated_at']
 AND {value} - ARRAY['note', 'incomplete_reason',
                     'incomplete_reason_other_note', 'created_at', 'updated_at'] = '{{}}'::jsonb
 AND ({value}->'note' = 'null'::jsonb OR
      (jsonb_typeof({value}->'note') = 'string' AND btrim({value}->>'note') <> ''))
 AND ({value}->'incomplete_reason' = 'null'::jsonb OR
      {value}->>'incomplete_reason' IN
      ('time_shortage', 'topic_difficulty', 'distraction', 'fatigue',
       'inappropriate_planning', 'personal_problem', 'other'))
 AND ({value}->'incomplete_reason_other_note' = 'null'::jsonb OR
      ({value}->>'incomplete_reason' = 'other'
       AND jsonb_typeof({value}->'incomplete_reason_other_note') = 'string'
       AND btrim({value}->>'incomplete_reason_other_note') <> ''))
 AND jsonb_typeof({value}->'created_at') = 'string'
 AND jsonb_typeof({value}->'updated_at') = 'string'
"""

QUESTION_RESULT = """
jsonb_typeof({value}) = 'object'
 AND {value} ?& ARRAY['actual_question_count', 'wrong_question_count',
                       'unanswered_question_count', 'wrong_reason',
                       'unanswered_reason', 'wrong_reason_other_note',
                       'unanswered_reason_other_note', 'note',
                       'created_at', 'updated_at']
 AND {value} - ARRAY['actual_question_count', 'wrong_question_count',
                     'unanswered_question_count', 'wrong_reason',
                     'unanswered_reason', 'wrong_reason_other_note',
                     'unanswered_reason_other_note', 'note',
                     'created_at', 'updated_at'] = '{{}}'::jsonb
 AND jsonb_typeof({value}->'actual_question_count') = 'number'
 AND jsonb_typeof({value}->'wrong_question_count') = 'number'
 AND jsonb_typeof({value}->'unanswered_question_count') = 'number'
 AND ({value}->>'actual_question_count')::bigint >= 0
 AND ({value}->>'wrong_question_count')::bigint >= 0
 AND ({value}->>'unanswered_question_count')::bigint >= 0
 AND ({value}->>'wrong_question_count')::bigint
     + ({value}->>'unanswered_question_count')::bigint
     <= ({value}->>'actual_question_count')::bigint
 AND ((({value}->>'wrong_question_count')::bigint = 0
       AND {value}->'wrong_reason' = 'null'::jsonb)
      OR (({value}->>'wrong_question_count')::bigint > 0
       AND {value}->>'wrong_reason' IN
       ('carelessness', 'conceptual_weakness', 'forgetfulness',
        'calculation_problem', 'time_shortage', 'option_hesitation', 'other')))
 AND ((({value}->>'unanswered_question_count')::bigint = 0
       AND {value}->'unanswered_reason' = 'null'::jsonb)
      OR (({value}->>'unanswered_question_count')::bigint > 0
       AND {value}->>'unanswered_reason' IN
       ('carelessness', 'conceptual_weakness', 'forgetfulness',
        'calculation_problem', 'time_shortage', 'option_hesitation', 'other')))
 AND ({value}->'wrong_reason_other_note' = 'null'::jsonb OR
      ({value}->>'wrong_reason' = 'other'
       AND jsonb_typeof({value}->'wrong_reason_other_note') = 'string'
       AND btrim({value}->>'wrong_reason_other_note') <> ''))
 AND ({value}->'unanswered_reason_other_note' = 'null'::jsonb OR
      ({value}->>'unanswered_reason' = 'other'
       AND jsonb_typeof({value}->'unanswered_reason_other_note') = 'string'
       AND btrim({value}->>'unanswered_reason_other_note') <> ''))
 AND ({value}->'note' = 'null'::jsonb OR
      (jsonb_typeof({value}->'note') = 'string' AND btrim({value}->>'note') <> ''))
 AND jsonb_typeof({value}->'created_at') = 'string'
 AND jsonb_typeof({value}->'updated_at') = 'string'
"""

BLOCK_REPORT = f"""
report IS NULL OR
(kind = 'ACTIVITY' AND ({COMPLETION_REPORT.replace('report IS NULL OR', '')}))
OR (kind IN ('STUDY', 'REVIEW', 'VIDEO') AND
    ({LEARNING_REPORT.format(value='report')}))
OR (kind = 'QUESTIONS'
 AND jsonb_typeof(report) = 'object'
 AND report ?& ARRAY['learning', 'question_result']
 AND report - ARRAY['learning', 'question_result'] = '{{}}'::jsonb
 AND (report->'learning' <> 'null'::jsonb OR
      report->'question_result' <> 'null'::jsonb)
 AND (report->'learning' = 'null'::jsonb OR
      ({LEARNING_REPORT.format(value="(report->'learning')")}))
 AND (report->'question_result' = 'null'::jsonb OR
      ({QUESTION_RESULT.format(value="(report->'question_result')")})))
"""

OLD_BLOCK_DETAILS = (
    BLOCK_DETAILS.replace(
        "(kind = 'ACTIVITY'", "(kind = 'ACTIVITY' AND questions_block_id IS NULL"
    )
    .replace(
        "(kind IN ('STUDY', 'REVIEW')",
        "(kind IN ('STUDY', 'REVIEW') AND questions_block_id IS NULL",
    )
    .replace("(kind = 'VIDEO'", "(kind = 'VIDEO' AND questions_block_id IS NULL")
    .replace(
        "(kind = 'QUESTIONS'", "(kind = 'QUESTIONS' AND questions_block_id IS NULL"
    )
    + """
OR (kind = 'QUESTION_REPORT' AND questions_block_id IS NOT NULL
 AND details ? 'note' AND details - 'note' = '{}'::jsonb
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
"""
)


def _replace_blockkind(values: tuple[str, ...]) -> None:
    op.execute("ALTER TYPE blockkind RENAME TO blockkind_old")
    labels = ", ".join(f"'{value}'" for value in values)
    op.execute(f"CREATE TYPE blockkind AS ENUM ({labels})")
    for table in ("study_plan_blocks", "study_favorite_plan_blocks"):
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN kind TYPE blockkind "
            "USING kind::text::blockkind"
        )
    op.execute("DROP TYPE blockkind_old")


def upgrade() -> None:
    op.drop_table("study_plan_question_results")
    op.drop_table("study_plan_learning_block_reports")
    op.drop_table("study_plan_activity_block_reports")
    op.drop_table("study_plan_todo_reports")

    op.drop_constraint(
        "ck_study_plan_blocks_semantics", "study_plan_blocks", type_="check"
    )
    op.drop_constraint(
        "ck_study_favorite_plan_blocks_semantics",
        "study_favorite_plan_blocks",
        type_="check",
    )
    op.execute("DELETE FROM study_plan_blocks WHERE kind = 'QUESTION_REPORT'")
    op.execute("DELETE FROM study_favorite_plan_blocks WHERE kind = 'QUESTION_REPORT'")
    op.drop_constraint(
        "uq_study_plan_blocks_questions", "study_plan_blocks", type_="unique"
    )
    op.drop_constraint(
        "fk_study_plan_blocks_questions", "study_plan_blocks", type_="foreignkey"
    )
    op.drop_constraint(
        "uq_study_favorite_plan_blocks_questions",
        "study_favorite_plan_blocks",
        type_="unique",
    )
    op.drop_constraint(
        "study_favorite_plan_blocks_questions_block_id_fkey",
        "study_favorite_plan_blocks",
        type_="foreignkey",
    )
    op.drop_column("study_plan_blocks", "questions_block_id")
    op.drop_column("study_favorite_plan_blocks", "questions_block_id")

    _replace_blockkind(("ACTIVITY", "STUDY", "REVIEW", "VIDEO", "QUESTIONS"))

    op.add_column(
        "study_plan_todos", sa.Column("report", postgresql.JSONB(), nullable=True)
    )
    op.add_column(
        "study_plan_blocks", sa.Column("report", postgresql.JSONB(), nullable=True)
    )
    op.create_check_constraint(
        "ck_study_plan_todos_report", "study_plan_todos", COMPLETION_REPORT
    )
    op.create_check_constraint(
        "ck_study_plan_blocks_semantics", "study_plan_blocks", BLOCK_DETAILS
    )
    op.create_check_constraint(
        "ck_study_favorite_plan_blocks_semantics",
        "study_favorite_plan_blocks",
        BLOCK_DETAILS,
    )
    op.create_check_constraint(
        "ck_study_plan_blocks_report", "study_plan_blocks", BLOCK_REPORT
    )
    op.execute("DROP TYPE learningincompletereason")
    op.execute("DROP TYPE questionoutcomereason")


def downgrade() -> None:
    op.execute(
        "CREATE TYPE learningincompletereason AS ENUM "
        "('TIME_SHORTAGE', 'TOPIC_DIFFICULTY', 'DISTRACTION', 'FATIGUE', "
        "'INAPPROPRIATE_PLANNING', 'PERSONAL_PROBLEM', 'OTHER')"
    )
    op.execute(
        "CREATE TYPE questionoutcomereason AS ENUM "
        "('CARELESSNESS', 'CONCEPTUAL_WEAKNESS', 'FORGETFULNESS', "
        "'CALCULATION_PROBLEM', 'TIME_SHORTAGE', 'OPTION_HESITATION', 'OTHER')"
    )

    op.drop_constraint(
        "ck_study_plan_blocks_report", "study_plan_blocks", type_="check"
    )
    op.drop_constraint(
        "ck_study_plan_todos_report", "study_plan_todos", type_="check"
    )
    op.drop_constraint(
        "ck_study_plan_blocks_semantics", "study_plan_blocks", type_="check"
    )
    op.drop_constraint(
        "ck_study_favorite_plan_blocks_semantics",
        "study_favorite_plan_blocks",
        type_="check",
    )
    op.drop_column("study_plan_blocks", "report")
    op.drop_column("study_plan_todos", "report")

    _replace_blockkind(
        ("ACTIVITY", "STUDY", "REVIEW", "VIDEO", "QUESTIONS", "QUESTION_REPORT")
    )
    op.add_column(
        "study_plan_blocks", sa.Column("questions_block_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "study_favorite_plan_blocks",
        sa.Column("questions_block_id", sa.Uuid(), nullable=True),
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
    op.create_foreign_key(
        "study_favorite_plan_blocks_questions_block_id_fkey",
        "study_favorite_plan_blocks",
        "study_favorite_plan_blocks",
        ["questions_block_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_study_favorite_plan_blocks_questions",
        "study_favorite_plan_blocks",
        ["questions_block_id"],
    )
    op.create_check_constraint(
        "ck_study_plan_blocks_semantics", "study_plan_blocks", OLD_BLOCK_DETAILS
    )
    op.create_check_constraint(
        "ck_study_favorite_plan_blocks_semantics",
        "study_favorite_plan_blocks",
        OLD_BLOCK_DETAILS,
    )

    learning_reason = postgresql.ENUM(
        "TIME_SHORTAGE",
        "TOPIC_DIFFICULTY",
        "DISTRACTION",
        "FATIGUE",
        "INAPPROPRIATE_PLANNING",
        "PERSONAL_PROBLEM",
        "OTHER",
        name="learningincompletereason",
        create_type=False,
    )
    question_reason = postgresql.ENUM(
        "CARELESSNESS",
        "CONCEPTUAL_WEAKNESS",
        "FORGETFULNESS",
        "CALCULATION_PROBLEM",
        "TIME_SHORTAGE",
        "OPTION_HESITATION",
        "OTHER",
        name="questionoutcomereason",
        create_type=False,
    )
    op.create_table(
        "study_plan_todo_reports",
        sa.Column("todo_id", sa.Uuid(), nullable=False),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_todo_reports_note_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["todo_id"], ["study_plan_todos.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("todo_id"),
    )
    op.create_table(
        "study_plan_activity_block_reports",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_activity_reports_note_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_blocks.id"],
            name="fk_study_activity_reports_block",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_learning_block_reports",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("incomplete_reason", learning_reason, nullable=True),
        sa.Column("incomplete_reason_other_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_learning_reports_note_not_blank",
        ),
        sa.CheckConstraint(
            "incomplete_reason_other_note IS NULL OR "
            "(incomplete_reason = 'OTHER' AND "
            "btrim(incomplete_reason_other_note) <> '')",
            name="ck_study_plan_learning_reports_other_note",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_blocks.id"],
            name="fk_study_learning_reports_block",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_question_results",
        sa.Column("report_block_id", sa.Uuid(), nullable=False),
        sa.Column("actual_question_count", sa.BIGINT(), nullable=False),
        sa.Column("wrong_question_count", sa.BIGINT(), nullable=False),
        sa.Column("unanswered_question_count", sa.BIGINT(), nullable=False),
        sa.Column("wrong_reason", question_reason, nullable=True),
        sa.Column("unanswered_reason", question_reason, nullable=True),
        sa.Column("wrong_reason_other_note", sa.Text(), nullable=True),
        sa.Column("unanswered_reason_other_note", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "actual_question_count >= 0 AND wrong_question_count >= 0 AND "
            "unanswered_question_count >= 0 AND wrong_question_count + "
            "unanswered_question_count <= actual_question_count",
            name="ck_study_plan_question_results_counts",
        ),
        sa.CheckConstraint(
            "(wrong_question_count = 0 AND wrong_reason IS NULL) OR "
            "(wrong_question_count > 0 AND wrong_reason IS NOT NULL)",
            name="ck_study_plan_question_results_wrong_reason",
        ),
        sa.CheckConstraint(
            "(unanswered_question_count = 0 AND unanswered_reason IS NULL) OR "
            "(unanswered_question_count > 0 AND unanswered_reason IS NOT NULL)",
            name="ck_study_plan_question_results_unanswered_reason",
        ),
        sa.CheckConstraint(
            "wrong_reason_other_note IS NULL OR (wrong_reason = 'OTHER' AND "
            "btrim(wrong_reason_other_note) <> '')",
            name="ck_study_plan_question_results_wrong_other_note",
        ),
        sa.CheckConstraint(
            "unanswered_reason_other_note IS NULL OR "
            "(unanswered_reason = 'OTHER' AND "
            "btrim(unanswered_reason_other_note) <> '')",
            name="ck_study_plan_question_results_unanswered_other_note",
        ),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_question_results_note_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["report_block_id"],
            ["study_plan_blocks.id"],
            name="fk_study_question_results_block",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("report_block_id"),
    )
