from datetime import date, datetime

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import JSONB

from src.shared.infra import BaseModel

from .. import domain


class ExamSeasonModel(BaseModel):
    __tablename__ = "exam_seasons"
    __table_args__ = (
        sa.CheckConstraint(
            "jalali_year >= 1400 AND jalali_year <= 1500",
            name="ck_exam_seasons_jalali_year_range",
        ),
        sa.UniqueConstraint(
            "kind",
            "jalali_year",
            name="uq_exam_seasons_kind_jalali_year",
        ),
        sa.Index(
            "uq_exam_seasons_single_active",
            "is_active",
            unique=True,
            postgresql_where=sa.text("is_active IS TRUE"),
        ),
    )

    id: so.Mapped[domain.ExamSeasonId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    kind: so.Mapped[domain.ExamSeasonKind] = so.mapped_column(
        sa.Enum(domain.ExamSeasonKind)
    )
    jalali_year: so.Mapped[int] = so.mapped_column(sa.SmallInteger())
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    is_active: so.Mapped[bool] = so.mapped_column(sa.Boolean(), default=False)


class ScheduledExamModel(BaseModel):
    __tablename__ = "scheduled_exams"
    __table_args__ = (
        sa.UniqueConstraint(
            "provider",
            "curriculum_id",
            "exam_date",
            name="uq_scheduled_exams_provider_curriculum_date",
        ),
    )

    id: so.Mapped[domain.ScheduledExamId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    provider: so.Mapped[domain.ExamProvider] = so.mapped_column(
        sa.Enum(domain.ExamProvider)
    )
    curriculum_id: so.Mapped[domain.CurriculumId] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    exam_season_id: so.Mapped[domain.ExamSeasonId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{ExamSeasonModel.__tablename__}.id", ondelete="RESTRICT"),
        index=True,
    )
    exam_date: so.Mapped[date] = so.mapped_column(sa.Date())
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class ScheduledExamSubjectModel(BaseModel):
    __tablename__ = "scheduled_exam_subjects"
    __table_args__ = (
        sa.CheckConstraint(
            "total_questions > 0",
            name="ck_scheduled_exam_subjects_total_positive",
        ),
        sa.CheckConstraint(
            "display_order >= 0",
            name="ck_scheduled_exam_subjects_display_order_non_negative",
        ),
        sa.UniqueConstraint(
            "scheduled_exam_id",
            "subject_id",
            name="uq_scheduled_exam_subjects_exam_subject",
        ),
        sa.UniqueConstraint(
            "scheduled_exam_id",
            "display_order",
            name="uq_scheduled_exam_subjects_exam_order",
        ),
    )

    id: so.Mapped[domain.ScheduledExamSubjectId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    scheduled_exam_id: so.Mapped[domain.ScheduledExamId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{ScheduledExamModel.__tablename__}.id", ondelete="CASCADE"),
        index=True,
    )
    subject_id: so.Mapped[domain.SubjectId] = so.mapped_column(sa.Uuid(as_uuid=True))
    total_questions: so.Mapped[int] = so.mapped_column(sa.Integer())
    display_order: so.Mapped[int] = so.mapped_column(sa.Integer())


class ScheduledExamSubjectSectionModel(BaseModel):
    __tablename__ = "scheduled_exam_subject_sections"
    __table_args__ = (
        sa.UniqueConstraint(
            "scheduled_exam_subject_id",
            "section_id",
            name="uq_scheduled_exam_subject_sections_subject_section",
        ),
    )

    id: so.Mapped[domain.ScheduledExamSubjectSectionId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    scheduled_exam_subject_id: so.Mapped[domain.ScheduledExamSubjectId] = (
        so.mapped_column(
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                f"{ScheduledExamSubjectModel.__tablename__}.id",
                ondelete="CASCADE",
            ),
            index=True,
        )
    )
    section_id: so.Mapped[domain.SectionId] = so.mapped_column(sa.Uuid(as_uuid=True))


class ExamAnalysisModel(BaseModel):
    __tablename__ = "exam_analyses"
    __table_args__ = (
        sa.CheckConstraint(
            "version > 0",
            name="ck_exam_analyses_version_positive",
        ),
        sa.CheckConstraint(
            "(status IN ('DRAFT', 'PROCESSING', 'FAILED') AND completed_at IS NULL) OR "
            "(status = 'COMPLETED' AND completed_at IS NOT NULL)",
            name="ck_exam_analyses_lifecycle",
        ),
        sa.UniqueConstraint(
            "student_id",
            "scheduled_exam_id",
            name="uq_exam_analyses_student_scheduled_exam",
        ),
        sa.Index("ix_exam_analyses_student_status", "student_id", "status"),
        sa.Index(
            "uq_exam_analyses_student_draft",
            "student_id",
            unique=True,
            postgresql_where=sa.text("status = 'DRAFT'"),
        ),
    )

    id: so.Mapped[domain.ExamAnalysisId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    student_id: so.Mapped[domain.UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True), index=True
    )
    scheduled_exam_id: so.Mapped[domain.ScheduledExamId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{ScheduledExamModel.__tablename__}.id", ondelete="RESTRICT"),
        index=True,
    )
    status: so.Mapped[domain.ExamAnalysisStatus] = so.mapped_column(
        sa.Enum(domain.ExamAnalysisStatus)
    )
    version: so.Mapped[int] = so.mapped_column(sa.Integer())
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    completed_at: so.Mapped[datetime | None]
    counselor_read_at: so.Mapped[datetime | None]


class ExamSubjectResultModel(BaseModel):
    __tablename__ = "exam_subject_results"
    __table_args__ = (
        sa.CheckConstraint(
            "total_questions > 0",
            name="ck_exam_subject_results_total_positive",
        ),
        sa.CheckConstraint(
            "correct >= 0 AND wrong >= 0 AND unanswered >= 0 AND uncertain_correct >= 0",
            name="ck_exam_subject_results_counts_non_negative",
        ),
        sa.CheckConstraint(
            "correct + wrong + unanswered = total_questions",
            name="ck_exam_subject_results_sum",
        ),
        sa.CheckConstraint(
            "uncertain_correct <= correct",
            name="ck_exam_subject_results_uncertain_le_correct",
        ),
        sa.UniqueConstraint(
            "exam_analysis_id",
            "scheduled_exam_subject_id",
            name="uq_exam_subject_results_analysis_scheduled_subject",
        ),
    )

    id: so.Mapped[domain.SubjectResultId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    exam_analysis_id: so.Mapped[domain.ExamAnalysisId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{ExamAnalysisModel.__tablename__}.id", ondelete="CASCADE"),
        index=True,
    )
    scheduled_exam_subject_id: so.Mapped[domain.ScheduledExamSubjectId] = (
        so.mapped_column(
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                f"{ScheduledExamSubjectModel.__tablename__}.id",
                ondelete="RESTRICT",
            ),
            index=True,
        )
    )
    total_questions: so.Mapped[int] = so.mapped_column(sa.Integer())
    correct: so.Mapped[int] = so.mapped_column(sa.Integer())
    wrong: so.Mapped[int] = so.mapped_column(sa.Integer())
    unanswered: so.Mapped[int] = so.mapped_column(sa.Integer())
    uncertain_correct: so.Mapped[int] = so.mapped_column(sa.Integer())
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class ExamQuestionAnalysisModel(BaseModel):
    __tablename__ = "exam_question_analyses"
    __table_args__ = (
        sa.CheckConstraint(
            "question_number > 0",
            name="ck_exam_question_analyses_qnum_positive",
        ),
        sa.UniqueConstraint(
            "exam_subject_result_id",
            "question_number",
            name="uq_exam_question_analyses_subject_qnum",
        ),
    )

    id: so.Mapped[domain.QuestionAnalysisId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    exam_subject_result_id: so.Mapped[domain.SubjectResultId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(
            f"{ExamSubjectResultModel.__tablename__}.id",
            ondelete="CASCADE",
        ),
        index=True,
    )
    scheduled_exam_subject_section_id: so.Mapped[
        domain.ScheduledExamSubjectSectionId
    ] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(
            f"{ScheduledExamSubjectSectionModel.__tablename__}.id",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    question_number: so.Mapped[int] = so.mapped_column(sa.Integer())
    response_status: so.Mapped[domain.ResponseStatus] = so.mapped_column(
        sa.Enum(domain.ResponseStatus)
    )
    reason: so.Mapped[domain.QuestionReason] = so.mapped_column(
        sa.Enum(domain.QuestionReason)
    )
    solution_understanding: so.Mapped[domain.SolutionUnderstanding] = so.mapped_column(
        sa.Enum(domain.SolutionUnderstanding)
    )
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class ExamAnalysisReportModel(BaseModel):
    __tablename__ = "exam_analysis_reports"

    exam_analysis_id: so.Mapped[domain.ExamAnalysisId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{ExamAnalysisModel.__tablename__}.id", ondelete="CASCADE"),
        primary_key=True,
    )
    report_data: so.Mapped[domain.ExamReportDataDict] = so.mapped_column(JSONB)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
