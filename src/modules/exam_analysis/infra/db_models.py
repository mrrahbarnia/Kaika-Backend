from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint

from src.shared.infra import BaseModel

from .. import domain


class ExamAnalysisModel(BaseModel):
    __tablename__ = "exam_analyses"
    __table_args__ = (
        sa.CheckConstraint(
            "length(trim(title)) > 0",
            name="ck_exam_analyses_title_not_empty",
        ),
        sa.CheckConstraint(
            "version > 0",
            name="ck_exam_analyses_version_positive",
        ),
        sa.CheckConstraint(
            "(status IN ('DRAFT', 'PROCESSING', 'FAILED') AND completed_at IS NULL) OR "
            "(status = 'COMPLETED' AND completed_at IS NOT NULL)",
            name="ck_exam_analyses_lifecycle",
        ),
        sa.Index("ix_exam_analyses_student_status", "student_id", "status"),
        sa.Index(
            "ix_exam_analyses_student_exam_date_page",
            "student_id",
            sa.column("exam_date", sa.Date()).desc(),
            sa.column("id", sa.Uuid(as_uuid=True)).desc(),
        ),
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
    title: so.Mapped[str] = so.mapped_column(sa.String(255))
    exam_date: so.Mapped[date] = so.mapped_column(sa.Date())
    status: so.Mapped[domain.ExamAnalysisStatus] = so.mapped_column(
        sa.Enum(domain.ExamAnalysisStatus)
    )
    version: so.Mapped[int] = so.mapped_column(sa.Integer())
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    completed_at: so.Mapped[datetime | None] = so.mapped_column(default=None)
    counselor_read_at: so.Mapped[datetime | None] = so.mapped_column(default=None)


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
            "subject_id",
            name="uq_exam_subject_results_analysis_subject",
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
    subject_id: so.Mapped[domain.SubjectId] = so.mapped_column(
        sa.Uuid(as_uuid=True), index=True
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
    question_number: so.Mapped[int] = so.mapped_column(sa.Integer())
    topic_id: so.Mapped[domain.TopicId] = so.mapped_column(
        sa.Uuid(as_uuid=True), index=True
    )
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
    __table_args__ = (sa.Index("ix_exam_analysis_reports_student_id", "student_id"),)

    exam_analysis_id: so.Mapped[domain.ExamAnalysisId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{ExamAnalysisModel.__tablename__}.id", ondelete="CASCADE"),
        primary_key=True,
    )
    student_id: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    exam_date: so.Mapped[date] = so.mapped_column(sa.Date())
    report_data: so.Mapped[dict[str, Any]] = so.mapped_column(JSONB)
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class ExamPeriodWindowModel(BaseModel):
    __tablename__ = "exam_analysis_period_windows"
    __table_args__ = (
        sa.CheckConstraint(
            "start_date <= end_date",
            name="ck_exam_period_windows_dates",
        ),
        sa.CheckConstraint(
            "max_exams > 0",
            name="ck_exam_period_windows_max_positive",
        ),
        ExcludeConstraint(
            (
                sa.func.daterange(
                    sa.column("start_date"), sa.column("end_date"), "[]"
                ),
                "&&",
            ),
            name="exclude_overlapping_period_windows",
            using="gist",
        ),
        sa.Index("ix_exam_period_windows_dates", "start_date", "end_date"),
    )

    id: so.Mapped[domain.PeriodWindowId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    start_date: so.Mapped[date] = so.mapped_column(sa.Date())
    end_date: so.Mapped[date] = so.mapped_column(sa.Date())
    max_exams: so.Mapped[int] = so.mapped_column(sa.Integer())
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
