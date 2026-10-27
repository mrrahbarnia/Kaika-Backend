from dataclasses import dataclass
from enum import StrEnum, auto
from typing import NewType
from uuid import UUID
from zoneinfo import ZoneInfo

TEHRAN_TIMEZONE = "Asia/Tehran"
TEHRAN = ZoneInfo(TEHRAN_TIMEZONE)

InsightReportId = NewType("InsightReportId", UUID)
PatternTrackerId = NewType("PatternTrackerId", UUID)
PrescriptionId = NewType("PrescriptionId", UUID)
DailyTelemetryId = NewType("DailyTelemetryId", UUID)
ExamAnalysisId = NewType("ExamAnalysisId", UUID)
CatalogId = NewType("CatalogId", UUID)
UserId = NewType("UserId", UUID)


class InsightReportStatus(StrEnum):
    GENERATING = auto()
    SYNTHESIZING = auto()
    PENDING_COUNSELOR_REVIEW = auto()
    PUBLISHED = auto()
    EXPIRED_AUTO_PUBLISHED = auto()
    REJECTED = auto()


class PatternType(StrEnum):
    SPEED_DEFICIT = auto()
    EBBINGHAUS_DECAY = auto()
    WINNING_FORMULA = auto()


class PatternStatus(StrEnum):
    EMERGING = auto()
    CONFIRMED = auto()
    RESOLVED = auto()
    DISMISSED = auto()


class PrescriptionType(StrEnum):
    ADD_TIMED_TESTS = auto()
    INCREASE_REVIEW_DOSAGE = auto()


class ComplianceStatus(StrEnum):
    PENDING = auto()
    COMPLIED = auto()
    PARTIALLY_COMPLIED = auto()
    IGNORED = auto()


class OutcomeStatus(StrEnum):
    PENDING = auto()
    IMPROVED = auto()
    UNRESOLVED = auto()


class InsightCategory(StrEnum):
    SUPERPOWER = auto()
    BOTTLENECK = auto()


@dataclass(frozen=True, kw_only=True)
class HabitTelemetrySnapshot:
    catalog_id: CatalogId | None
    planned_minutes: int
    actual_minutes: int
    unplanned_minutes: int = 0
    study_minutes: int
    review_minutes: int
    video_minutes: int
    timed_question_minutes: int
    practice_question_minutes: int
    educational_question_minutes: int = 0
    exam_question_minutes: int = 0
    question_blocks_executed_count: int = 0


@dataclass(frozen=True, kw_only=True)
class QuestionModeMetricsSnapshot:
    question_mode: str
    attempted_count: int
    correct_count: int
    wrong_count: int
    unanswered_count: int


@dataclass(frozen=True, kw_only=True)
class ExamSubjectSnapshot:
    catalog_id: CatalogId
    total_questions: int
    correct_count: int
    wrong_count: int
    unanswered_count: int
    accuracy_rate: float
    reasons_count: dict[str, int]
    subject_weight: float = 1.0

