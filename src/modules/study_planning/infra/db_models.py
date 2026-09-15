from datetime import date, datetime, time

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import BIGINT, JSONB

from src.shared.infra import BaseModel

from .. import domain

_BLOCK_DETAILS_CHECK = """
(kind = 'ACTIVITY' AND questions_block_id IS NULL
 AND details ?& ARRAY['activity_type', 'note']
 AND details - ARRAY['activity_type', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'activity_type') = 'string'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
OR
(kind IN ('STUDY', 'REVIEW') AND questions_block_id IS NULL
 AND details ?& ARRAY['catalog_id', 'material', 'resource_ids', 'note']
 AND details - ARRAY['catalog_id', 'material', 'resource_ids', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'catalog_id') = 'string'
 AND jsonb_typeof(details->'material') = 'string'
 AND jsonb_typeof(details->'resource_ids') = 'array'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> ''))
 AND (details->>'material' = 'supplementary_book_lesson'
      OR jsonb_array_length(details->'resource_ids') = 0))
OR
(kind = 'VIDEO' AND questions_block_id IS NULL
 AND details ?& ARRAY['catalog_id', 'instructor_ids', 'note']
 AND details - ARRAY['catalog_id', 'instructor_ids', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'catalog_id') = 'string'
 AND jsonb_typeof(details->'instructor_ids') = 'array'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
OR
(kind = 'QUESTIONS' AND questions_block_id IS NULL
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
OR
(kind = 'QUESTION_REPORT' AND questions_block_id IS NOT NULL
 AND details ? 'note' AND details - 'note' = '{}'::jsonb
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
"""


class StudyPlanModel(BaseModel):
    __tablename__ = "study_plans"
    __table_args__ = (
        sa.CheckConstraint(
            "(source = 'SELF' AND creator_id = student_id) OR "
            "(source = 'COUNSELOR' AND creator_id <> student_id)",
            name="ck_study_plans_authorship",
        ),
        sa.CheckConstraint("revision > 0", name="ck_study_plans_revision_positive"),
        sa.UniqueConstraint(
            "student_id",
            "plan_date",
            "source",
            name="uq_study_plans_student_date_source",
        ),
        sa.Index("ix_study_plans_student_date", "student_id", "plan_date"),
        sa.Index("ix_study_plans_creator_date", "creator_id", "plan_date"),
    )

    id: so.Mapped[domain.PlanId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    student_id: so.Mapped[domain.StudentId] = so.mapped_column(sa.Uuid(as_uuid=True))
    source: so.Mapped[domain.PlanSource] = so.mapped_column(sa.Enum(domain.PlanSource))
    creator_id: so.Mapped[domain.CreatorId] = so.mapped_column(sa.Uuid(as_uuid=True))
    plan_date: so.Mapped[date]
    revision: so.Mapped[int] = so.mapped_column(BIGINT)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class FavoriteStudyPlanOwnerModel(BaseModel):
    __tablename__ = "study_favorite_plan_owners"
    __table_args__ = (
        sa.CheckConstraint(
            "favorite_count >= 0",
            name="ck_study_favorite_plan_owners_count_nonnegative",
        ),
    )

    owner_id: so.Mapped[domain.CreatorId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    favorite_count: so.Mapped[int] = so.mapped_column(BIGINT, default=0)


class FavoriteStudyPlanModel(BaseModel):
    __tablename__ = "study_favorite_plans"
    __table_args__ = (
        sa.CheckConstraint(
            "revision > 0", name="ck_study_favorite_plans_revision_positive"
        ),
        sa.CheckConstraint(
            "btrim(name) <> '' AND char_length(name) <= 100",
            name="ck_study_favorite_plans_name",
        ),
        sa.Index("ix_study_favorite_plans_owner_updated", "owner_id", "updated_at"),
    )

    id: so.Mapped[domain.FavoritePlanId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    owner_id: so.Mapped[domain.CreatorId] = so.mapped_column(sa.Uuid(as_uuid=True))
    name: so.Mapped[str] = so.mapped_column(sa.String(100))
    revision: so.Mapped[int] = so.mapped_column(BIGINT)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class FavoriteStudyPlanTodoModel(BaseModel):
    __tablename__ = "study_favorite_plan_todos"
    __table_args__ = (
        sa.CheckConstraint(
            "position >= 0", name="ck_study_favorite_plan_todos_position"
        ),
        sa.CheckConstraint(
            "(kind IN ('WAKE_UP', 'SLEEP') AND scheduled_time IS NOT NULL "
            "AND text IS NULL) OR "
            "(kind = 'OTHER' AND text IS NOT NULL AND btrim(text) <> '')",
            name="ck_study_favorite_plan_todos_content",
        ),
        sa.UniqueConstraint(
            "plan_id", "position", name="uq_study_favorite_plan_todos_position"
        ),
        sa.Index(
            "uq_study_favorite_plan_todos_fixed_kind",
            "plan_id",
            "kind",
            unique=True,
            postgresql_where=sa.text("kind IN ('WAKE_UP', 'SLEEP')"),
        ),
    )

    id: so.Mapped[domain.FavoritePlanTodoId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    plan_id: so.Mapped[domain.FavoritePlanId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_favorite_plans.id", ondelete="CASCADE"),
    )
    kind: so.Mapped[domain.TodoKind] = so.mapped_column(sa.Enum(domain.TodoKind))
    scheduled_time: so.Mapped[time | None] = so.mapped_column(sa.Time)
    text: so.Mapped[str | None] = so.mapped_column(sa.Text)
    position: so.Mapped[int]


class FavoriteStudyPlanBlockModel(BaseModel):
    __tablename__ = "study_favorite_plan_blocks"
    __table_args__ = (
        sa.CheckConstraint(
            "start_time <> end_time", name="ck_study_favorite_plan_blocks_time_order"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(details) = 'object'",
            name="ck_study_favorite_plan_blocks_details_object",
        ),
        sa.CheckConstraint(
            _BLOCK_DETAILS_CHECK,
            name="ck_study_favorite_plan_blocks_semantics",
        ),
        sa.UniqueConstraint(
            "plan_id", "start_time", name="uq_study_favorite_plan_blocks_start"
        ),
    )

    id: so.Mapped[domain.FavoritePlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    plan_id: so.Mapped[domain.FavoritePlanId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_favorite_plans.id", ondelete="CASCADE"),
    )
    start_time: so.Mapped[time] = so.mapped_column(sa.Time)
    end_time: so.Mapped[time] = so.mapped_column(sa.Time)
    kind: so.Mapped[domain.BlockKind] = so.mapped_column(sa.Enum(domain.BlockKind))
    questions_block_id: so.Mapped[domain.FavoritePlanBlockId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_favorite_plan_blocks.id", ondelete="CASCADE"),
        unique=True,
    )
    details: so.Mapped[dict[str, object]] = so.mapped_column(JSONB)


class StudyPlanTodoModel(BaseModel):
    __tablename__ = "study_plan_todos"
    __table_args__ = (
        sa.CheckConstraint(
            "position >= 0", name="ck_study_plan_todos_position_nonnegative"
        ),
        sa.CheckConstraint(
            "(kind IN ('WAKE_UP', 'SLEEP') AND scheduled_at IS NOT NULL "
            "AND text IS NULL) OR "
            "(kind = 'OTHER' AND text IS NOT NULL AND btrim(text) <> '')",
            name="ck_study_plan_todos_content",
        ),
        sa.UniqueConstraint(
            "plan_id", "position", name="uq_study_plan_todos_plan_position"
        ),
        sa.Index(
            "uq_study_plan_todos_fixed_kind",
            "plan_id",
            "kind",
            unique=True,
            postgresql_where=sa.text("kind IN ('WAKE_UP', 'SLEEP')"),
        ),
    )

    id: so.Mapped[domain.PlanTodoId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    plan_id: so.Mapped[domain.PlanId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plans.id", ondelete="CASCADE"),
    )
    kind: so.Mapped[domain.TodoKind] = so.mapped_column(sa.Enum(domain.TodoKind))
    scheduled_at: so.Mapped[datetime | None]
    text: so.Mapped[str | None] = so.mapped_column(sa.Text)
    position: so.Mapped[int]


class StudyPlanBlockModel(BaseModel):
    __tablename__ = "study_plan_blocks"
    __table_args__ = (
        sa.CheckConstraint(
            "starts_at < ends_at", name="ck_study_plan_blocks_time_order"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(details) = 'object'",
            name="ck_study_plan_blocks_details_object",
        ),
        sa.CheckConstraint(_BLOCK_DETAILS_CHECK, name="ck_study_plan_blocks_semantics"),
        sa.UniqueConstraint(
            "plan_id", "starts_at", name="uq_study_plan_blocks_plan_start"
        ),
        sa.Index("ix_study_plan_blocks_plan_time", "plan_id", "starts_at"),
    )

    id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    plan_id: so.Mapped[domain.PlanId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plans.id", ondelete="CASCADE"),
    )
    starts_at: so.Mapped[datetime]
    ends_at: so.Mapped[datetime]
    kind: so.Mapped[domain.BlockKind] = so.mapped_column(sa.Enum(domain.BlockKind))
    questions_block_id: so.Mapped[domain.PlanBlockId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        unique=True,
    )
    details: so.Mapped[dict[str, object]] = so.mapped_column(JSONB)


class StudyPlanTodoReportModel(BaseModel):
    __tablename__ = "study_plan_todo_reports"
    __table_args__ = (
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_todo_reports_note_not_blank",
        ),
    )

    todo_id: so.Mapped[domain.PlanTodoId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_todos.id", ondelete="CASCADE"),
        primary_key=True,
    )
    completed: so.Mapped[bool]
    note: so.Mapped[str | None] = so.mapped_column(sa.Text)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class StudyPlanActivityBlockReportModel(BaseModel):
    __tablename__ = "study_plan_activity_block_reports"
    __table_args__ = (
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_activity_reports_note_not_blank",
        ),
    )

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    completed: so.Mapped[bool]
    note: so.Mapped[str | None] = so.mapped_column(sa.Text)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class StudyPlanLearningBlockReportModel(BaseModel):
    __tablename__ = "study_plan_learning_block_reports"
    __table_args__ = (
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
    )

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    note: so.Mapped[str | None] = so.mapped_column(sa.Text)
    incomplete_reason: so.Mapped[domain.LearningIncompleteReason | None] = (
        so.mapped_column(sa.Enum(domain.LearningIncompleteReason))
    )
    incomplete_reason_other_note: so.Mapped[str | None] = so.mapped_column(sa.Text)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class StudyPlanQuestionResultModel(BaseModel):
    __tablename__ = "study_plan_question_results"
    __table_args__ = (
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
    )

    report_block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    actual_question_count: so.Mapped[int] = so.mapped_column(BIGINT)
    wrong_question_count: so.Mapped[int] = so.mapped_column(BIGINT)
    unanswered_question_count: so.Mapped[int] = so.mapped_column(BIGINT)
    wrong_reason: so.Mapped[domain.QuestionOutcomeReason | None] = so.mapped_column(
        sa.Enum(domain.QuestionOutcomeReason)
    )
    unanswered_reason: so.Mapped[domain.QuestionOutcomeReason | None] = (
        so.mapped_column(sa.Enum(domain.QuestionOutcomeReason))
    )
    wrong_reason_other_note: so.Mapped[str | None] = so.mapped_column(sa.Text)
    unanswered_reason_other_note: so.Mapped[str | None] = so.mapped_column(sa.Text)
    note: so.Mapped[str | None] = so.mapped_column(sa.Text)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
