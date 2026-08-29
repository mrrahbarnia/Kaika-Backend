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
        sa.CheckConstraint("wake_at < sleep_at", name="ck_study_plans_awake_window"),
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
    wake_at: so.Mapped[datetime]
    sleep_at: so.Mapped[datetime]
    revision: so.Mapped[int] = so.mapped_column(BIGINT)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class StudyPlanBlockModel(BaseModel):
    __tablename__ = "study_plan_blocks"
    __table_args__ = (
        sa.CheckConstraint(
            "starts_at < ends_at", name="ck_study_plan_blocks_time_order"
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


class StudyPlanActivityBlockModel(BaseModel):
    __tablename__ = "study_plan_activity_blocks"
    __table_args__ = (
        sa.CheckConstraint(
            "activity_type = 'OTHER' OR note IS NULL",
            name="ck_study_plan_activity_blocks_note",
        ),
    )

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    activity_type: so.Mapped[domain.ActivityType] = so.mapped_column(
        sa.Enum(domain.ActivityType)
    )
    note: so.Mapped[str | None] = so.mapped_column(sa.Text)


class StudyPlanStudyBlockModel(BaseModel):
    __tablename__ = "study_plan_study_blocks"
    __table_args__ = (
        sa.CheckConstraint(
            "(study_method IN ('STUDY', 'REVIEW') AND study_material IS NOT NULL "
            "AND question_type IS NULL) OR "
            "(study_method = 'QUESTIONS' AND study_material IS NULL "
            "AND question_type IS NOT NULL) OR "
            "(study_method = 'VIDEO' AND study_material IS NULL AND question_type IS NULL)",
            name="ck_study_plan_study_blocks_subtype",
        ),
    )

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_plan_blocks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    catalog_id: so.Mapped[domain.CatalogId] = so.mapped_column(sa.Uuid(as_uuid=True))
    study_method: so.Mapped[domain.StudyMethod] = so.mapped_column(
        sa.Enum(domain.StudyMethod)
    )
    study_material: so.Mapped[domain.StudyMaterial | None] = so.mapped_column(
        sa.Enum(domain.StudyMaterial)
    )
    question_type: so.Mapped[domain.QuestionType | None] = so.mapped_column(
        sa.Enum(domain.QuestionType)
    )
