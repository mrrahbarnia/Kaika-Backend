from dataclasses import dataclass
from datetime import date, datetime

from pydantic import BaseModel, Field

from .. import domain


class SynthesizedSectionNarrative(BaseModel):
    section_id: str
    narrative: str
    action_text: str


class SynthesizedReportPayload(BaseModel):
    general_narrative: str
    sections: list[SynthesizedSectionNarrative] = Field(
        default_factory=list[SynthesizedSectionNarrative]
    )


@dataclass(frozen=True, kw_only=True)
class GenerateBiweeklyReportsBatchCommand:
    period_start_date: date
    period_end_date: date
    batch_size: int = 50


@dataclass(frozen=True, kw_only=True)
class SynthesizeReportNarrativeCommand:
    report_id: domain.InsightReportId


@dataclass(frozen=True, kw_only=True)
class CounselorDecisionCommand:
    report_id: domain.InsightReportId
    counselor_id: domain.UserId
    decision: str  # "APPROVE" or "REJECT"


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
    evidence_payload: domain.StructuredReportDict
    narrative_text: str | None
    has_habit_telemetry: bool
    published_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class CounselorReportDetailView:
    id: domain.InsightReportId
    student_id: domain.UserId
    period_start_date: date
    period_end_date: date
    status: domain.InsightReportStatus
    evidence_payload: domain.StructuredReportDict
    narrative_text: str | None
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
    target_block_count: int
    current_completed_count: int
    compliance_status: domain.ComplianceStatus
    outcome_status: domain.OutcomeStatus
