import datetime as dt
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint

from src.shared.infra import BaseModel

from .. import domain


class InsightGenerationRunModel(BaseModel):
    __tablename__ = "insight_generation_runs"
    __table_args__ = (
        sa.CheckConstraint(
            "period_start_date <= period_end_date",
            name="ck_insight_generation_runs_period_dates",
        ),
        sa.CheckConstraint(
            "(period_end_date - period_start_date) >= 2",
            name="ck_insight_generation_runs_min_duration",
        ),
        sa.CheckConstraint(
            "reports_created_count >= 0 AND nudges_emitted_count >= 0",
            name="ck_insight_generation_runs_counts_nonnegative",
        ),
        ExcludeConstraint(
            (
                sa.func.daterange(
                    sa.column("period_start_date"),
                    sa.column("period_end_date"),
                    "[]",
                ),
                "&&",
            ),
            where=sa.text("status <> 'FAILED'"),
            name="ex_insight_generation_runs_no_overlap",
            using="gist",
        ),
    )

    id: so.Mapped[domain.GenerationRunId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    period_start_date: so.Mapped[dt.date] = so.mapped_column(sa.Date)
    period_end_date: so.Mapped[dt.date] = so.mapped_column(sa.Date)
    requested_by_user_id: so.Mapped[domain.UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )
    updated_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )
    last_processed_student_id: so.Mapped[domain.UserId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    error_message: so.Mapped[str | None] = so.mapped_column(sa.Text)
    started_at: so.Mapped[dt.datetime | None] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    completed_at: so.Mapped[dt.datetime | None] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    status: so.Mapped[domain.GenerationRunStatus] = so.mapped_column(
        sa.Enum(domain.GenerationRunStatus),
        default=domain.GenerationRunStatus.PENDING,
    )
    reports_created_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    nudges_emitted_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)


class InsightReportModel(BaseModel):
    __tablename__ = "insight_reports"
    __table_args__ = (
        sa.UniqueConstraint(
            "student_id",
            "period_start_date",
            "period_end_date",
            name="uq_insight_reports_period",
        ),
        sa.CheckConstraint(
            "period_start_date <= period_end_date",
            name="ck_insight_reports_period_dates",
        ),
        sa.Index(
            "ix_insight_reports_student_period_page",
            "student_id",
            sa.text("period_start_date DESC"),
            sa.text("id DESC"),
        ),
        sa.Index(
            "ix_insight_reports_counselor_pending",
            "student_id",
            "status",
            postgresql_where=sa.text("status = 'PENDING_COUNSELOR_REVIEW'"),
        ),
        sa.Index(
            "ix_insight_reports_synthesis_queue",
            "created_at",
            "id",
            postgresql_where=sa.text("status IN ('GENERATING', 'SYNTHESIZING')"),
        ),
        sa.Index(
            "ix_insight_reports_generation_run_id",
            "generation_run_id",
        ),
    )

    id: so.Mapped[domain.InsightReportId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    generation_run_id: so.Mapped[domain.GenerationRunId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("insight_generation_runs.id", ondelete="RESTRICT"),
    )
    student_id: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    period_start_date: so.Mapped[dt.date] = so.mapped_column(sa.Date)
    period_end_date: so.Mapped[dt.date] = so.mapped_column(sa.Date)
    status: so.Mapped[domain.InsightReportStatus] = so.mapped_column(
        sa.Enum(domain.InsightReportStatus)
    )
    report_content: so.Mapped[domain.ReportContentDict] = so.mapped_column(JSONB)
    created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )
    updated_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )
    reviewed_by_user_id: so.Mapped[domain.UserId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    counselor_reviewed_at: so.Mapped[dt.datetime | None] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    counselor_read_at: so.Mapped[dt.datetime | None] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    published_at: so.Mapped[dt.datetime | None] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    has_habit_telemetry: so.Mapped[bool] = so.mapped_column(sa.Boolean, default=False)


class InsightReportExamModel(BaseModel):
    __tablename__ = "insight_report_exams"
    __table_args__ = (
        sa.PrimaryKeyConstraint(
            "report_id", "exam_analysis_id", name="pk_insight_report_exams"
        ),
        sa.Index("ix_insight_report_exams_exam_id", "exam_analysis_id"),
    )

    report_id: so.Mapped[domain.InsightReportId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("insight_reports.id", ondelete="CASCADE"),
        primary_key=True,
    )
    exam_analysis_id: so.Mapped[domain.ExamAnalysisId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("insight_completed_exams.exam_analysis_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )


class StudentPatternModel(BaseModel):
    __tablename__ = "insight_student_patterns"
    __table_args__ = (
        sa.UniqueConstraint(
            "student_id",
            "pattern_type",
            "catalog_id",
            name="uq_insight_student_patterns_key",
        ),
        sa.CheckConstraint(
            "occurrences_count >= 1",
            name="ck_insight_patterns_occurrences_positive",
        ),
        sa.CheckConstraint(
            "consecutive_clean_count >= 0",
            name="ck_insight_patterns_clean_nonnegative",
        ),
        sa.CheckConstraint(
            "(catalog_scope = 'SUBJECT' AND subject_id = catalog_id) "
            "OR (catalog_scope = 'SECTION' AND subject_id <> catalog_id)",
            name="ck_insight_patterns_scope_subject_consistency",
        ),
    )

    id: so.Mapped[domain.PatternTrackerId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    student_id: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    pattern_type: so.Mapped[domain.PatternType] = so.mapped_column(
        sa.Enum(domain.PatternType)
    )
    catalog_id: so.Mapped[domain.CatalogId] = so.mapped_column(sa.Uuid(as_uuid=True))
    subject_id: so.Mapped[domain.CatalogId] = so.mapped_column(sa.Uuid(as_uuid=True))
    catalog_scope: so.Mapped[domain.CatalogScope] = so.mapped_column(
        sa.Enum(domain.CatalogScope)
    )
    status: so.Mapped[domain.PatternStatus] = so.mapped_column(
        sa.Enum(domain.PatternStatus)
    )
    first_detected_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    last_detected_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    resolved_at: so.Mapped[dt.datetime | None] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )
    updated_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )
    occurrences_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=1)
    consecutive_clean_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)


class StudentPrescriptionModel(BaseModel):
    __tablename__ = "insight_student_prescriptions"
    __table_args__ = (
        sa.CheckConstraint(
            "target_minutes > 0",
            name="ck_insight_prescriptions_target_positive",
        ),
        sa.CheckConstraint(
            "current_completed_minutes >= 0",
            name="ck_insight_prescriptions_completed_nonnegative",
        ),
        sa.CheckConstraint(
            "baseline_error_count >= 0 AND baseline_error_rate >= 0.0 AND baseline_error_rate <= 1.0",
            name="ck_insight_prescriptions_baseline_nonnegative",
        ),
        sa.Index(
            "ix_insight_prescriptions_pattern_id",
            "pattern_id",
        ),
        sa.Index(
            "ix_insight_prescriptions_report_id",
            "report_id",
        ),
    )

    id: so.Mapped[domain.PrescriptionId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    pattern_id: so.Mapped[domain.PatternTrackerId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("insight_student_patterns.id", ondelete="CASCADE"),
    )
    prescription_type: so.Mapped[domain.PrescriptionType] = so.mapped_column(
        sa.Enum(domain.PrescriptionType)
    )
    target_minutes: so.Mapped[int] = so.mapped_column(sa.Integer)
    baseline_error_count: so.Mapped[int] = so.mapped_column(sa.Integer)
    baseline_error_rate: so.Mapped[float] = so.mapped_column(sa.Float)
    prescribed_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )
    report_id: so.Mapped[domain.InsightReportId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("insight_reports.id", ondelete="CASCADE"),
    )
    evaluated_at: so.Mapped[dt.datetime | None] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    current_completed_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    compliance_status: so.Mapped[domain.ComplianceStatus] = so.mapped_column(
        sa.Enum(domain.ComplianceStatus),
        default=domain.ComplianceStatus.PENDING,
    )
    outcome_status: so.Mapped[domain.OutcomeStatus] = so.mapped_column(
        sa.Enum(domain.OutcomeStatus),
        default=domain.OutcomeStatus.PENDING,
    )
    activation_status: so.Mapped[domain.PrescriptionActivationStatus] = (
        so.mapped_column(
            sa.Enum(domain.PrescriptionActivationStatus),
            default=domain.PrescriptionActivationStatus.ACTIVE,
        )
    )


class DailyTelemetryModel(BaseModel):
    __tablename__ = "insight_daily_telemetry"
    __table_args__ = (
        sa.UniqueConstraint(
            "student_id",
            "date",
            "catalog_id",
            postgresql_nulls_not_distinct=True,
            name="uq_insight_daily_telemetry_bucket",
        ),
        sa.CheckConstraint(
            "planned_minutes >= 0 "
            "AND actual_minutes >= 0 "
            "AND unplanned_minutes >= 0 "
            "AND study_minutes >= 0 "
            "AND review_minutes >= 0 "
            "AND video_minutes >= 0 "
            "AND timed_question_minutes >= 0 "
            "AND practice_question_minutes >= 0 "
            "AND educational_question_minutes >= 0 "
            "AND exam_question_minutes >= 0 "
            "AND review_question_minutes >= 0 "
            "AND question_blocks_executed_count >= 0",
            name="ck_insight_daily_telemetry_nonnegative",
        ),
    )

    id: so.Mapped[domain.DailyTelemetryId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    student_id: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    date: so.Mapped[dt.date] = so.mapped_column(sa.Date)
    created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )
    updated_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )
    catalog_id: so.Mapped[domain.CatalogId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    planned_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    actual_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    unplanned_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    study_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    review_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    video_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    timed_question_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    practice_question_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    educational_question_minutes: so.Mapped[int] = so.mapped_column(
        sa.Integer, default=0
    )
    exam_question_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    review_question_minutes: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    question_blocks_executed_count: so.Mapped[int] = so.mapped_column(
        sa.Integer, default=0
    )


class BlockQuestionResultModel(BaseModel):
    __tablename__ = "insight_block_question_results"
    __table_args__ = (
        sa.CheckConstraint(
            "attempted_count >= 0 "
            "AND correct_count >= 0 "
            "AND wrong_count >= 0 "
            "AND unanswered_count >= 0",
            name="ck_insight_block_questions_counts_nonnegative",
        ),
        sa.Index(
            "ix_insight_block_questions_student_date",
            "student_id",
            "date",
        ),
    )

    block_id: so.Mapped[domain.PlanBlockId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    student_id: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    date: so.Mapped[dt.date] = so.mapped_column(sa.Date)
    catalog_id: so.Mapped[domain.CatalogId] = so.mapped_column(sa.Uuid(as_uuid=True))
    question_mode: so.Mapped[domain.TelemetryQuestionMode] = so.mapped_column(
        sa.Enum(domain.TelemetryQuestionMode)
    )
    created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )
    updated_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )
    attempted_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    correct_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    wrong_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    unanswered_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)


class CompletedExamProjectionModel(BaseModel):
    __tablename__ = "insight_completed_exams"
    __table_args__ = (
        sa.Index(
            "ix_insight_completed_exams_student_date",
            "student_id",
            sa.text("exam_date DESC"),
            sa.text("exam_analysis_id DESC"),
        ),
        sa.Index(
            "ix_insight_completed_exams_student_season_date",
            "student_id",
            "exam_season_id",
            sa.text("exam_date DESC"),
        ),
    )

    exam_analysis_id: so.Mapped[domain.ExamAnalysisId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    student_id: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    scheduled_exam_id: so.Mapped[domain.ScheduledExamId] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    provider: so.Mapped[domain.InsightExamProvider] = so.mapped_column(
        sa.Enum(domain.InsightExamProvider)
    )
    curriculum_id: so.Mapped[domain.CurriculumId] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    exam_season_id: so.Mapped[domain.ExamSeasonId] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    exam_title: so.Mapped[str] = so.mapped_column(sa.String(128))
    exam_date: so.Mapped[dt.date] = so.mapped_column(sa.Date)
    subjects: so.Mapped[list[domain.CompletedExamSubjectDict]] = so.mapped_column(
        JSONB,
        server_default=sa.text("'[]'::jsonb"),
    )
    created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )


class StudyPlanProjectionModel(BaseModel):
    __tablename__ = "insight_study_plan_projections"
    __table_args__ = (
        sa.CheckConstraint(
            "revision >= 0",
            name="ck_insight_study_plan_projections_revision_nonnegative",
        ),
        sa.Index(
            "ix_insight_study_plan_projections_counselor_cleanup",
            "student_id",
            "creator_id",
            "plan_date",
            postgresql_where=sa.text("is_deleted = false AND creator_id <> student_id"),
        ),
    )

    plan_id: so.Mapped[domain.PlanId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    student_id: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    creator_id: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    plan_date: so.Mapped[dt.date] = so.mapped_column(sa.Date)
    plan_created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True)
    )
    blocks: so.Mapped[list[domain.PlannedBlockProjectionDict]] = so.mapped_column(
        JSONB,
        server_default=sa.text("'[]'::jsonb"),
    )
    created_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )
    updated_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )
    revision: so.Mapped[int] = so.mapped_column(sa.Integer, default=1)
    is_deleted: so.Mapped[bool] = so.mapped_column(sa.Boolean, default=False)


class EventReceiptModel(BaseModel):
    __tablename__ = "insight_event_receipts"
    __table_args__ = (
        sa.PrimaryKeyConstraint(
            "event_id", "handler_name", name="pk_insight_event_receipts"
        ),
    )

    event_id: so.Mapped[UUID] = so.mapped_column(sa.Uuid(as_uuid=True))
    handler_name: so.Mapped[str] = so.mapped_column(sa.String(128))
    processed_at: so.Mapped[dt.datetime] = so.mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
    )
