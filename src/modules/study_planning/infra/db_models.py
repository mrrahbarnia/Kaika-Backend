from datetime import date, datetime

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import BIGINT

from src.shared.infra import BaseModel

from .. import domain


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
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_blocks_note_not_blank",
        ),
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
    note: so.Mapped[str | None] = so.mapped_column(sa.Text)


class StudyPlanActivityBlockModel(BaseModel):
    __tablename__ = "study_plan_activity_blocks"

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    activity_type: so.Mapped[domain.ActivityType] = so.mapped_column(
        sa.Enum(domain.ActivityType)
    )


class StudyPlanLearningBlockModel(BaseModel):
    __tablename__ = "study_plan_learning_blocks"

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    catalog_id: so.Mapped[domain.CatalogId] = so.mapped_column(sa.Uuid(as_uuid=True))


class StudyPlanMaterialBlockModel(BaseModel):
    __tablename__ = "study_plan_material_blocks"

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_learning_blocks.block_id", ondelete="CASCADE"),
        primary_key=True,
    )
    material: so.Mapped[domain.StudyMaterial] = so.mapped_column(
        sa.Enum(domain.StudyMaterial)
    )


class StudyPlanMaterialResourceModel(BaseModel):
    __tablename__ = "study_plan_material_block_resources"

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_material_blocks.block_id", ondelete="CASCADE"),
        primary_key=True,
    )
    resource_id: so.Mapped[domain.ResourceId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )


class StudyPlanVideoInstructorModel(BaseModel):
    __tablename__ = "study_plan_video_block_instructors"

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_learning_blocks.block_id", ondelete="CASCADE"),
        primary_key=True,
    )
    instructor_id: so.Mapped[domain.InstructorId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )


class StudyPlanQuestionBlockModel(BaseModel):
    __tablename__ = "study_plan_question_blocks"
    __table_args__ = (
        sa.CheckConstraint(
            "suggested_question_count IS NULL OR suggested_question_count > 0",
            name="ck_study_plan_question_blocks_count_positive",
        ),
    )

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_learning_blocks.block_id", ondelete="CASCADE"),
        primary_key=True,
    )
    question_type: so.Mapped[domain.QuestionType] = so.mapped_column(
        sa.Enum(domain.QuestionType)
    )
    question_mode: so.Mapped[domain.QuestionMode] = so.mapped_column(
        sa.Enum(domain.QuestionMode)
    )
    question_origin: so.Mapped[domain.QuestionOrigin] = so.mapped_column(
        sa.Enum(domain.QuestionOrigin)
    )
    suggested_question_count: so.Mapped[int | None] = so.mapped_column(BIGINT)


class StudyPlanQuestionResourceModel(BaseModel):
    __tablename__ = "study_plan_question_block_resources"

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_question_blocks.block_id", ondelete="CASCADE"),
        primary_key=True,
    )
    resource_id: so.Mapped[domain.ResourceId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )


class StudyPlanQuestionReportBlockModel(BaseModel):
    __tablename__ = "study_plan_question_report_blocks"

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    questions_block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_question_blocks.block_id", ondelete="CASCADE"),
        unique=True,
    )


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
        sa.ForeignKey("study_plan_activity_blocks.block_id", ondelete="CASCADE"),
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
        sa.ForeignKey("study_plan_learning_blocks.block_id", ondelete="CASCADE"),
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
        sa.ForeignKey("study_plan_question_report_blocks.block_id", ondelete="CASCADE"),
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
