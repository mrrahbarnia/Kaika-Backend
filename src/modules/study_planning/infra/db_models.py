from datetime import date, datetime, time
from typing import TypedDict

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import BIGINT, JSONB

from src.shared.infra import BaseModel

from .. import domain


class ActivityBlockDetailsPayload(TypedDict):
    activity_type: str
    note: str | None


class LearningBlockDetailsPayload(TypedDict):
    catalog_id: str
    material: str
    resource_ids: list[str]
    note: str | None


class VideoBlockDetailsPayload(TypedDict):
    catalog_id: str
    instructor_ids: list[str]
    note: str | None


class QuestionsBlockDetailsPayload(TypedDict):
    catalog_id: str
    question_type: str
    question_mode: str
    question_origin: str
    suggested_question_count: int | None
    resource_ids: list[str]
    note: str | None


type BlockDetailsPayload = (
    ActivityBlockDetailsPayload
    | LearningBlockDetailsPayload
    | VideoBlockDetailsPayload
    | QuestionsBlockDetailsPayload
)

_BLOCK_DETAILS_CHECK = """
(kind = 'ACTIVITY'
 AND details ?& ARRAY['activity_type', 'note']
 AND details - ARRAY['activity_type', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'activity_type') = 'string'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
OR
(kind IN ('STUDY', 'REVIEW')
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
(kind = 'VIDEO'
 AND details ?& ARRAY['catalog_id', 'instructor_ids', 'note']
 AND details - ARRAY['catalog_id', 'instructor_ids', 'note'] = '{}'::jsonb
 AND jsonb_typeof(details->'catalog_id') = 'string'
 AND jsonb_typeof(details->'instructor_ids') = 'array'
 AND (details->'note' = 'null'::jsonb OR
      (jsonb_typeof(details->'note') = 'string' AND btrim(details->>'note') <> '')))
OR
(kind = 'QUESTIONS'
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

_COMPLETION_REPORT_CHECK = """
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

_LEARNING_REPORT_SHAPE = """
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

_QUESTION_RESULT_SHAPE = """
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
 AND (({value}->>'wrong_question_count')::bigint = 0
      AND {value}->'wrong_reason' = 'null'::jsonb
      OR ({value}->>'wrong_question_count')::bigint > 0
      AND {value}->>'wrong_reason' IN
      ('carelessness', 'conceptual_weakness', 'forgetfulness',
       'calculation_problem', 'time_shortage', 'option_hesitation', 'other'))
 AND (({value}->>'unanswered_question_count')::bigint = 0
      AND {value}->'unanswered_reason' = 'null'::jsonb
      OR ({value}->>'unanswered_question_count')::bigint > 0
      AND {value}->>'unanswered_reason' IN
      ('carelessness', 'conceptual_weakness', 'forgetfulness',
       'calculation_problem', 'time_shortage', 'option_hesitation', 'other'))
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

_BLOCK_REPORT_CHECK = f"""
report IS NULL OR
(kind = 'ACTIVITY' AND ({_COMPLETION_REPORT_CHECK.replace('report IS NULL OR\n', '')}))
OR
(kind IN ('STUDY', 'REVIEW', 'VIDEO') AND
 ({_LEARNING_REPORT_SHAPE.format(value='report')}))
OR
(kind = 'QUESTIONS'
 AND jsonb_typeof(report) = 'object'
 AND report ?& ARRAY['learning', 'question_result']
 AND report - ARRAY['learning', 'question_result'] = '{{}}'::jsonb
 AND (report->'learning' <> 'null'::jsonb OR
      report->'question_result' <> 'null'::jsonb)
 AND (report->'learning' = 'null'::jsonb OR
      ({_LEARNING_REPORT_SHAPE.format(value="(report->'learning')")}))
 AND (report->'question_result' = 'null'::jsonb OR
      ({_QUESTION_RESULT_SHAPE.format(value="(report->'question_result')")})))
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
    details: so.Mapped[BlockDetailsPayload] = so.mapped_column(JSONB)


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
        sa.CheckConstraint(
            _COMPLETION_REPORT_CHECK,
            name="ck_study_plan_todos_report",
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
    report: so.Mapped[dict[str, object] | None] = so.mapped_column(JSONB)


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
        sa.CheckConstraint(_BLOCK_REPORT_CHECK, name="ck_study_plan_blocks_report"),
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
    details: so.Mapped[BlockDetailsPayload] = so.mapped_column(JSONB)
    report: so.Mapped[dict[str, object] | None] = so.mapped_column(JSONB)
