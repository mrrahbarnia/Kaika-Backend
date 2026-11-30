import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum, auto
from typing import Any, Literal, NewType, NotRequired, Protocol, TypedDict
from uuid import UUID
from zoneinfo import ZoneInfo

TEHRAN_TIMEZONE = "Asia/Tehran"
TEHRAN = ZoneInfo(TEHRAN_TIMEZONE)

MIN_REPORT_PERIOD_DAYS: int = 3
MAX_ACTIVE_REPEATING_SECTIONS_PER_SUBJECT: int = 2
ACTIVE_PROVIDER_RECENT_EXAMS_LOOKBACK: int = 2
SPEED_DEFICIT_MIN_ERRORS: int = 1
EBBINGHAUS_DECAY_MIN_ERRORS: int = 2

type AcademicTrack = Literal["mathematics", "experimental_sciences", "humanities"]

GenerationRunId = NewType("GenerationRunId", UUID)
InsightReportId = NewType("InsightReportId", UUID)
StudentHabitLedgerId = NewType("StudentHabitLedgerId", UUID)
PatternTrackerId = NewType("PatternTrackerId", UUID)
PrescriptionId = NewType("PrescriptionId", UUID)
DailyTelemetryId = NewType("DailyTelemetryId", UUID)
ExamAnalysisId = NewType("ExamAnalysisId", UUID)
ScheduledExamId = NewType("ScheduledExamId", UUID)
CurriculumId = NewType("CurriculumId", UUID)
ExamSeasonId = NewType("ExamSeasonId", UUID)
PlanId = NewType("PlanId", UUID)
PlanBlockId = NewType("PlanBlockId", UUID)
CatalogId = NewType("CatalogId", UUID)
UserId = NewType("UserId", UUID)


class GenerationRunStatus(StrEnum):
    PENDING = auto()
    RUNNING = auto()
    COMPLETED = auto()
    FAILED = auto()


class InsightExamProvider(StrEnum):
    MAZE = auto()
    GHALAMCHI = auto()


class CatalogScope(StrEnum):
    SUBJECT = auto()
    SECTION = auto()


class PrescriptionActivationStatus(StrEnum):
    """
    Activation lifecycle state of a student prescription.

    - ACTIVE: Surfaced as an active prescription card in the current report.
    - DORMANT_BACKLOG: Parked unworked SECTION weakness (non-repeating or past Top-2 cap);
      never expired at cycle close and wakes up to ACTIVE when the section enters an upcoming exam.
    - AWAITING_RETEST: SECTION prescription the student already worked on (COMPLIED or >0 mins);
      does not wake up as a reminder card, held solely to grade clinical outcome on the next retest.
    """

    ACTIVE = auto()
    DORMANT_BACKLOG = auto()
    AWAITING_RETEST = auto()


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
    STRENGTHEN_FOUNDATIONAL_PRACTICE = auto()
    ANCHOR_PRE_EXAM_REVIEW = auto()


class ComplianceStatus(StrEnum):
    PENDING = auto()
    COMPLIED = auto()
    PARTIALLY_COMPLIED = auto()
    IGNORED = auto()


class OutcomeStatus(StrEnum):
    PENDING = auto()
    IMPROVED = auto()
    PARTIALLY_IMPROVED = auto()
    UNRESOLVED = auto()


class InsightCategory(StrEnum):
    SUPERPOWER = auto()
    BOTTLENECK = auto()
    PRESCRIPTION_MILESTONE = auto()
    SUSTAINED_MASTERY = auto()


class ChartType(StrEnum):
    RATIO_COMPARISON = auto()
    ERROR_DISTRIBUTION = auto()
    LONGITUDINAL_FREQUENCY = auto()
    TREND_DELTA = auto()


class ConfidenceLevel(StrEnum):
    EMERGING = auto()
    CONFIRMED = auto()


class PatternStability(StrEnum):
    PERSISTENT = auto()
    FLUCTUATING = auto()
    ISOLATED = auto()


class IntraPeriodTrend(StrEnum):
    IMPROVING = auto()
    REGRESSING = auto()
    VOLATILE = auto()
    STABLE = auto()


class TelemetryBlockKind(StrEnum):
    STUDY = auto()
    REVIEW = auto()
    VIDEO = auto()
    QUESTIONS = auto()
    REST = auto()
    OTHER = auto()


class TelemetryQuestionMode(StrEnum):
    TIMED = auto()
    PRACTICE = auto()
    EDUCATIONAL = auto()
    EXAM = auto()
    REVIEW = auto()


class StudentCadenceAction(StrEnum):
    GENERATE_REPORT = auto()
    SEND_NUDGE = auto()
    SKIP_INACTIVE = auto()


@dataclass(frozen=True, kw_only=True)
class BlockTelemetryBreakdown:
    study_minutes: int
    review_minutes: int
    video_minutes: int
    timed_question_minutes: int
    practice_question_minutes: int
    educational_question_minutes: int
    exam_question_minutes: int
    review_question_minutes: int = 0
    question_blocks_executed_count: int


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
    review_question_minutes: int = 0
    question_blocks_executed_count: int = 0
    pre_exam_review_minutes: int = 0
    daily_review_minutes: Mapping[dt.date, int] = field(
        default_factory=dict[dt.date, int]
    )
    daily_study_minutes: Mapping[dt.date, int] = field(
        default_factory=dict[dt.date, int]
    )


@dataclass(frozen=True, kw_only=True)
class QuestionModeMetricsSnapshot:
    question_mode: TelemetryQuestionMode
    attempted_count: int
    correct_count: int
    wrong_count: int
    unanswered_count: int


class ReasonsCountDict(TypedDict, total=False):
    NOT_STUDIED: int
    INCOMPLETE_LEARNING: int
    FORGOTTEN: int
    INSUFFICIENT_TEST_MASTERY: int
    TIME_SHORTAGE: int
    POOR_TIME_MANAGEMENT: int
    QUESTION_READING_OR_COMPREHENSION_ERROR: int
    SOLVING_OR_CALCULATION_ERROR: int
    HESITATION_BETWEEN_OPTIONS: int
    STRESS_OR_ANXIETY: int
    DISTRACTION_OR_LOW_FOCUS: int
    POOR_PHYSICAL_CONDITION: int


type ExamReasonKey = Literal[
    "NOT_STUDIED",
    "INCOMPLETE_LEARNING",
    "FORGOTTEN",
    "INSUFFICIENT_TEST_MASTERY",
    "TIME_SHORTAGE",
    "POOR_TIME_MANAGEMENT",
    "QUESTION_READING_OR_COMPREHENSION_ERROR",
    "SOLVING_OR_CALCULATION_ERROR",
    "HESITATION_BETWEEN_OPTIONS",
    "STRESS_OR_ANXIETY",
    "DISTRACTION_OR_LOW_FOCUS",
    "POOR_PHYSICAL_CONDITION",
]


class SolutionUnderstandingCountsDict(TypedDict, total=False):
    SELF_UNDERSTOOD: int
    UNDERSTOOD_WITH_SOLUTION: int
    STILL_NOT_UNDERSTOOD: int


ReasonsCount = ReasonsCountDict


@dataclass(frozen=True, kw_only=True)
class ExamSubjectSnapshot:
    catalog_id: CatalogId
    total_questions: int
    correct_count: int
    wrong_count: int
    unanswered_count: int
    accuracy_rate: float
    reasons_count: ReasonsCountDict
    exam_analysis_id: ExamAnalysisId
    exam_title: str
    exam_date: dt.date
    subject_weight: float = 1.0
    catalog_scope: CatalogScope = CatalogScope.SUBJECT
    subject_id: CatalogId | None = None
    still_not_understood_count: int = 0


@dataclass(frozen=True, kw_only=True)
class UpcomingExamContext:
    upcoming_exams_by_section: Mapping[CatalogId, tuple[str, ...]]
    upcoming_exam_dates_by_section: Mapping[CatalogId, dt.date]


@dataclass(frozen=True, kw_only=True)
class ChartPayload:
    chart_type: ChartType
    student_value: float
    recommended_value: float | None = None
    unit: str = "PERCENT"
    labels: tuple[str, ...] = ()
    data_points: tuple[float, ...] = ()


@dataclass(frozen=True, kw_only=True)
class QuestionBlockTelemetrySummary:
    catalog_id: CatalogId
    total_executed_blocks: int
    reported_blocks_count: int
    educational_attempted: int
    educational_correct: int
    relevant_attempted: int
    relevant_correct: int = 0
    relevant_seconds: int
    total_attempted: int = 0
    total_correct: int = 0


type DiagnosticKey = Literal[
    # Speed Deficit diagnostics
    "time_management_errors",
    "unreported_blocks_count",
    "pace_ratio",
    "standard_pace_seconds",
    "actual_pace_seconds",
    "pace_delta_seconds",
    "stepped_target_pace_seconds",
    "prescribed_target_minutes",
    "foundational_accuracy",
    # Ebbinghaus Decay diagnostics
    "prior_7d_review_minutes",
    "pre_exam_review_minutes",
    "pre_exam_review_ratio",
    "standard_review_dosage",
    "forgotten_errors",
    "discipline",
    "weekly_variance_detected",
    "variance_note",
    # Winning Formula diagnostics
    "accuracy_rate",
    "is_breakthrough",
    "is_zero_error_mastery",
    # Proportional error rate, sustained mastery winning blueprint, and stateful clinical follow-up diagnostics
    "error_rate",
    "total_questions",
    "total_study_minutes",
    "weekly_study_minutes",
    "study_minutes",
    "review_minutes",
    "video_minutes",
    "timed_question_minutes",
    "practice_question_minutes",
    "educational_question_minutes",
    "exam_question_minutes",
    "review_question_minutes",
    "total_attempted_questions",
    "prior_prescription_type",
    "prior_target_minutes",
    "prior_completed_minutes",
    "prior_compliance_status",
    "prior_outcome_status",
    "prior_error_rate",
    "current_error_rate",
    "adaptation_reason",
    "intra_period_trend",
    # Dual-Track SUBJECT / SECTION & upcoming schedule diagnostics
    "catalog_scope",
    "upcoming_exam_titles",
    "still_not_understood_count",
    "is_backlog_wakeup",
    "is_dual_provider_repeat",
    "shared_credit_with_subject",
]

type DiagnosticValue = int | float | str | bool | list[str] | None
type DiagnosticFacts = Mapping[DiagnosticKey, DiagnosticValue]
type DiagnosticFactsDict = dict[DiagnosticKey, DiagnosticValue]


@dataclass(frozen=True, kw_only=True)
class EvaluatedSignal:
    category: InsightCategory
    pattern_type: PatternType
    catalog_id: CatalogId
    mark_impact: float
    headline: str
    chart: ChartPayload
    prescription_type: PrescriptionType | None
    action_text: str
    target_minutes: int = 0
    stability: PatternStability = PatternStability.ISOLATED
    triggered_exams: tuple[str, ...] = ()
    clean_exams: tuple[str, ...] = ()
    diagnostic_facts: DiagnosticFacts = field(default_factory=dict[DiagnosticKey, Any])
    error_rate: float = 0.0
    total_questions: int = 0
    catalog_scope: CatalogScope = CatalogScope.SUBJECT
    subject_id: CatalogId | None = None

    @property
    def computed_error_rate(self) -> float:
        """Returns normalized error rate relative to total section questions.

        Falls back to raw error frequency if total_questions is zero/unpopulated.
        """
        if self.error_rate > 0.0:
            return self.error_rate
        if self.total_questions > 0:
            return self.error_frequency / self.total_questions
        return float(self.error_frequency)

    @property
    def error_frequency(self) -> int:
        """Returns the count of questions lost to the underlying mistake cause."""
        time_err = self.diagnostic_facts.get("time_management_errors")
        if isinstance(time_err, int):
            return time_err

        forgotten_err = self.diagnostic_facts.get("forgotten_errors")
        if isinstance(forgotten_err, int):
            return forgotten_err

        return round(self.mark_impact)


@dataclass(frozen=True, kw_only=True)
class EvidenceMetrics:
    student_value: float
    recommended_value: float
    mark_impact: float
    stability: PatternStability
    triggered_exams: tuple[str, ...]
    clean_exams: tuple[str, ...]
    diagnostic_facts: DiagnosticFacts = field(default_factory=dict[DiagnosticKey, Any])


@dataclass(frozen=True, kw_only=True)
class EvidenceCard:
    chart: ChartPayload
    metrics: EvidenceMetrics
    historical_comparison: str | None = None


@dataclass(frozen=True, kw_only=True)
class RecommendationCard:
    prescription_type: PrescriptionType | None
    confidence_level: ConfidenceLevel
    repetition_count: int
    action_text: str
    target_minutes: int = 0


@dataclass(frozen=True, kw_only=True)
class InsightReportSection:
    section_id: str
    category: InsightCategory
    pattern_type: PatternType
    catalog_id: CatalogId
    headline: str
    narrative: str
    evidence: EvidenceCard
    recommendation: RecommendationCard
    catalog_scope: CatalogScope
    subject_id: CatalogId


@dataclass(frozen=True, kw_only=True)
class BackloggedSectionSignal:
    signal: EvaluatedSignal
    subject_id: CatalogId


@dataclass(frozen=True, kw_only=True)
class SectionSelectionResult:
    active_sections: list[InsightReportSection]
    backlogged_signals: list[BackloggedSectionSignal]
    woken_prescription_ids: tuple[PrescriptionId, ...]


@dataclass(frozen=True, kw_only=True)
class ClinicalFollowUpData:
    prior_prescription_type: PrescriptionType
    target_minutes: int
    completed_minutes: int
    compliance_status: ComplianceStatus
    outcome_status: OutcomeStatus
    previous_errors_count: int | None = None
    current_errors_count: int | None = None
    previous_error_rate: float | None = None
    current_error_rate: float | None = None


@dataclass(frozen=True, kw_only=True)
class AdaptedPrescription:
    headline: str
    prescription_type: PrescriptionType | None
    target_minutes: int
    action_text: str
    adaptation_reason: Literal[
        "PIVOT_TIMED_TO_FOUNDATION",
        "MAINTAIN_FOUNDATION_DEEPEN_FOCUS",
        "GRADUATE_FOUNDATION_TO_TIMED",
        "PIVOT_DOSAGE_TO_PRE_EXAM_QUESTION_REVIEW",
        "PIVOT_PASSIVE_TO_ACTIVE_QUESTION_REVIEW",
        "MICRO_DOSING_RESTART",
        "CONTINUATION",
    ]


@dataclass(frozen=True, kw_only=True)
class InsightCourseGroup:
    course_id: CatalogId
    course_name: str
    score_percentage: float | None
    overview_narrative: str
    sections: tuple[InsightReportSection, ...]


@dataclass(frozen=True, kw_only=True)
class ReportSummaryPayload:
    # TODO - Do we need total_superpowers at all?
    total_superpowers: int
    total_bottlenecks: int
    has_habit_telemetry: bool
    total_milestones: int = 0
    total_masteries: int = 0


@dataclass(frozen=True, kw_only=True)
class StructuredReportPayload:
    general_narrative: str
    summary: ReportSummaryPayload
    sections: tuple[InsightReportSection, ...]
    courses: tuple[InsightCourseGroup, ...] = ()


class ChartPayloadDict(TypedDict):
    chart_type: str
    student_value: float
    recommended_value: float | None
    unit: str
    labels: list[str]
    data_points: list[float]


class EvidenceMetricsDict(TypedDict):
    student_value: float
    recommended_value: float
    mark_impact: float
    stability: str
    triggered_exams: list[str]
    clean_exams: list[str]
    diagnostic_facts: DiagnosticFactsDict


class EvidenceCardDict(TypedDict):
    chart: ChartPayloadDict
    metrics: EvidenceMetricsDict
    historical_comparison: str | None


class ClinicalFollowUpDict(TypedDict):
    prior_prescription_type: str
    target_minutes: int
    completed_minutes: int
    compliance_status: str
    outcome_status: str
    previous_errors_count: NotRequired[int | None]
    current_errors_count: NotRequired[int | None]
    previous_error_rate: NotRequired[float | None]
    current_error_rate: NotRequired[float | None]


class RecommendationCardDict(TypedDict):
    prescription_type: str | None
    confidence_level: str
    repetition_count: int
    action_text: str
    target_minutes: int


class ReportSectionDict(TypedDict):
    section_id: str
    category: str
    pattern_type: str
    catalog_id: str
    catalog_scope: str
    subject_id: str
    headline: str
    narrative: str
    evidence: EvidenceCardDict
    recommendation: RecommendationCardDict


class ReportSummaryDict(TypedDict):
    total_superpowers: int
    total_bottlenecks: int
    has_habit_telemetry: bool
    total_milestones: NotRequired[int]
    total_masteries: NotRequired[int]


class ReportCourseGroupDict(TypedDict):
    course_id: str
    course_name: str
    score_percentage: float | None
    overview_narrative: str
    sections: list[ReportSectionDict]


class ReportContentDict(TypedDict):
    general_narrative: str
    summary: ReportSummaryDict
    sections: list[ReportSectionDict]
    courses: NotRequired[list[ReportCourseGroupDict]]


class CompletedExamSectionDict(TypedDict):
    section_id: str
    wrong_count: int
    unanswered_count: int
    uncertain_correct_count: int
    reasons_count: ReasonsCountDict
    solution_understanding_counts: SolutionUnderstandingCountsDict


class CompletedExamSubjectDict(TypedDict):
    subject_id: str
    score_percentage: float
    total_questions: int
    correct_count: int
    wrong_count: int
    unanswered_count: int
    reasons_count: ReasonsCountDict
    tested_section_ids: list[str]
    sections: list[CompletedExamSectionDict]


class PlannedBlockProjectionDict(TypedDict):
    block_id: str
    catalog_id: str
    block_kind: str
    planned_minutes: int
    question_mode: str | None


class ExamSectionScoreInput(Protocol):
    @property
    def section_id(self) -> UUID | str: ...

    @property
    def wrong_count(self) -> int: ...

    @property
    def unanswered_count(self) -> int: ...

    @property
    def uncertain_correct_count(self) -> int: ...

    @property
    def reasons_count(self) -> Mapping[Any, int]: ...

    @property
    def solution_understanding_counts(self) -> Mapping[Any, int]: ...


class ExamSubjectScoreInput(Protocol):
    @property
    def subject_id(self) -> UUID | str: ...

    @property
    def score_percentage(self) -> float: ...

    @property
    def total_questions(self) -> int: ...

    @property
    def correct_count(self) -> int: ...

    @property
    def wrong_count(self) -> int: ...

    @property
    def unanswered_count(self) -> int: ...

    @property
    def reasons_count(self) -> Mapping[Any, int]: ...

    @property
    def tested_section_ids(self) -> Sequence[UUID | str]: ...

    @property
    def sections(self) -> Sequence[ExamSectionScoreInput]: ...


class AggregatedCatalogExamStats(TypedDict):
    total_questions: int
    poor_time_count: int
    forgotten_count: int
    poor_time_rate: float
    forgotten_rate: float
