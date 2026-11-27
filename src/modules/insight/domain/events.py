from dataclasses import dataclass
from datetime import date

from src.shared.const import DomainEvent

from . import types


@dataclass(frozen=True, kw_only=True)
class InsightReportAwaitingCounselor(DomainEvent):
    report_id: types.InsightReportId
    student_id: types.UserId
    period_start_date: date
    period_end_date: date


@dataclass(frozen=True, kw_only=True)
class InsightReportPublished(DomainEvent):
    report_id: types.InsightReportId
    student_id: types.UserId
    period_start_date: date
    period_end_date: date
    is_auto_released: bool


@dataclass(frozen=True, kw_only=True)
class StudentExamAnalysisNudgeRequested(DomainEvent):
    student_id: types.UserId
    period_start_date: date
    period_end_date: date
    study_minutes: int


@dataclass(frozen=True, kw_only=True)
class InsightPeriodGenerationRequested(DomainEvent):
    run_id: types.GenerationRunId
    period_start_date: date
    period_end_date: date
    requested_by_user_id: types.UserId
