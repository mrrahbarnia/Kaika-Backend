from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from .. import domain


class SynthesizedSectionNarrative(BaseModel):
    section_id: str
    narrative: str


class SynthesizedCourseOverview(BaseModel):
    course_id: str
    overview_narrative: str


class SynthesizedReportPayload(BaseModel):
    general_narrative: str
    courses: list[SynthesizedCourseOverview] = Field(
        default_factory=list[SynthesizedCourseOverview]
    )
    sections: list[SynthesizedSectionNarrative] = Field(
        default_factory=list[SynthesizedSectionNarrative]
    )


@dataclass(frozen=True, kw_only=True)
class RequestPeriodGenerationCommand:
    period_start_date: date
    period_end_date: date
    requested_by_user_id: domain.UserId
    is_platform_admin: bool


@dataclass(frozen=True, kw_only=True)
class InsightGenerationRunView:
    id: domain.GenerationRunId
    period_start_date: date
    period_end_date: date
    requested_by_user_id: domain.UserId
    status: domain.GenerationRunStatus
    last_processed_student_id: domain.UserId | None
    reports_created_count: int
    nudges_emitted_count: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class SynthesizeReportNarrativeCommand:
    report_id: domain.InsightReportId


@dataclass(frozen=True, kw_only=True)
class PreparedReportSignals:
    report: domain.InsightReport
    student_name: str
    exam_titles: tuple[str, ...]
    catalog_names: dict[domain.CatalogId, tuple[str, str | None]]
    detected_signals: list[domain.EvaluatedSignal]
    curated_signals: list[domain.EvaluatedSignal]
    sections: list[domain.InsightReportSection]
    courses: tuple[domain.InsightCourseGroup, ...] = ()
    course_scores: dict[domain.CatalogId, float] = field(
        default_factory=dict[domain.CatalogId, float]
    )
    existing_pattern_occurrences: dict[tuple[domain.PatternType, domain.CatalogId], int]
    existing_pattern_ids: dict[
        tuple[domain.PatternType, domain.CatalogId], domain.PatternTrackerId
    ]
    backlogged_section_signals: list[domain.BackloggedSectionSignal] = field(
        default_factory=list[domain.BackloggedSectionSignal]
    )
    woken_prescription_ids: tuple[domain.PrescriptionId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class CounselorDecisionCommand:
    report_id: domain.InsightReportId
    counselor_id: domain.UserId
    decision: Literal["APPROVE", "REJECT"]


@dataclass(frozen=True, kw_only=True)
class AutoReleaseExpiredReportsCommand:
    sla_hours: int = 48


@dataclass(frozen=True, kw_only=True)
class StudentReportSummaryView:
    id: domain.InsightReportId
    period_start_date: date
    period_end_date: date
    status: domain.InsightReportStatus
    has_habit_telemetry: bool
    total_superpowers: int
    total_bottlenecks: int
    published_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class StudentReportDetailView:
    id: domain.InsightReportId
    student_id: domain.UserId
    period_start_date: date
    period_end_date: date
    status: domain.InsightReportStatus
    report_content: domain.ReportContentDict
    has_habit_telemetry: bool
    published_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class CounselorReportDetailView:
    id: domain.InsightReportId
    student_id: domain.UserId
    period_start_date: date
    period_end_date: date
    status: domain.InsightReportStatus
    report_content: domain.ReportContentDict
    has_habit_telemetry: bool
    published_at: datetime | None
    counselor_reviewed_at: datetime | None
    counselor_read_at: datetime | None
    reviewed_by_user_id: domain.UserId | None


@dataclass(frozen=True, kw_only=True)
class StudentPatternSummaryView:
    id: domain.PatternTrackerId
    pattern_type: domain.PatternType
    catalog_id: domain.CatalogId
    catalog_scope: domain.CatalogScope
    subject_id: domain.CatalogId
    status: domain.PatternStatus
    occurrences_count: int
    consecutive_clean_count: int
    first_detected_at: datetime
    last_detected_at: datetime
    resolved_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class PrescriptionDetailView:
    id: domain.PrescriptionId
    pattern_id: domain.PatternTrackerId
    prescription_type: domain.PrescriptionType
    target_catalog_id: domain.CatalogId
    target_minutes: int
    current_completed_minutes: int
    compliance_status: domain.ComplianceStatus
    outcome_status: domain.OutcomeStatus
