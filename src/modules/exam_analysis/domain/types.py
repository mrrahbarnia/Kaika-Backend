from enum import StrEnum, auto
from typing import NewType, TypedDict
from uuid import UUID
from zoneinfo import ZoneInfo

TEHRAN_TIMEZONE = "Asia/Tehran"
TEHRAN = ZoneInfo(TEHRAN_TIMEZONE)

ExamAnalysisId = NewType("ExamAnalysisId", UUID)
SubjectResultId = NewType("SubjectResultId", UUID)
QuestionAnalysisId = NewType("QuestionAnalysisId", UUID)
UserId = NewType("UserId", UUID)
CurriculumId = NewType("CurriculumId", UUID)
SubjectId = NewType("SubjectId", UUID)
SectionId = NewType("SectionId", UUID)
ExamSeasonId = NewType("ExamSeasonId", UUID)
ScheduledExamId = NewType("ScheduledExamId", UUID)
ScheduledExamSubjectId = NewType("ScheduledExamSubjectId", UUID)
ScheduledExamSubjectSectionId = NewType("ScheduledExamSubjectSectionId", UUID)


class ExamSeasonKind(StrEnum):
    ACADEMIC_YEAR = auto()
    SUMMER = auto()


class ExamProvider(StrEnum):
    MAZE = auto()
    GHALAMCHI = auto()


class ExamAnalysisStatus(StrEnum):
    DRAFT = auto()
    PROCESSING = auto()
    COMPLETED = auto()
    FAILED = auto()


class CounselorExamReadStatus(StrEnum):
    READ = auto()
    UNREAD = auto()
    UNASSIGNED = auto()


class ResponseStatus(StrEnum):
    WRONG = auto()
    UNANSWERED = auto()
    CORRECT_UNCERTAIN = auto()


class ReasonCategory(StrEnum):
    KNOWLEDGE = auto()
    SKILL = auto()
    PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL = auto()


class QuestionReason(StrEnum):
    # Knowledge related
    NOT_STUDIED = auto()
    INCOMPLETE_LEARNING = auto()
    FORGOTTEN = auto()
    INSUFFICIENT_TEST_MASTERY = auto()

    # Skill related
    POOR_TIME_MANAGEMENT = auto()
    QUESTION_READING_OR_COMPREHENSION_ERROR = auto()
    SOLVING_OR_CALCULATION_ERROR = auto()
    HESITATION_BETWEEN_OPTIONS = auto()

    # Physical / psychological / environmental
    STRESS_OR_ANXIETY = auto()
    DISTRACTION_OR_LOW_FOCUS = auto()
    POOR_PHYSICAL_CONDITION = auto()
    COGNITIVE_FATIGUE = auto()

    @property
    def category(self) -> ReasonCategory:
        return REASON_TO_CATEGORY[self]


class SolutionUnderstanding(StrEnum):
    SELF_UNDERSTOOD = auto()
    UNDERSTOOD_WITH_SOLUTION = auto()
    STILL_NOT_UNDERSTOOD = auto()


REASON_TO_CATEGORY: dict[QuestionReason, ReasonCategory] = {
    QuestionReason.NOT_STUDIED: ReasonCategory.KNOWLEDGE,
    QuestionReason.INCOMPLETE_LEARNING: ReasonCategory.KNOWLEDGE,
    QuestionReason.FORGOTTEN: ReasonCategory.KNOWLEDGE,
    QuestionReason.INSUFFICIENT_TEST_MASTERY: ReasonCategory.KNOWLEDGE,
    QuestionReason.POOR_TIME_MANAGEMENT: ReasonCategory.SKILL,
    QuestionReason.QUESTION_READING_OR_COMPREHENSION_ERROR: ReasonCategory.SKILL,
    QuestionReason.SOLVING_OR_CALCULATION_ERROR: ReasonCategory.SKILL,
    QuestionReason.HESITATION_BETWEEN_OPTIONS: ReasonCategory.SKILL,
    QuestionReason.STRESS_OR_ANXIETY: (
        ReasonCategory.PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL
    ),
    QuestionReason.DISTRACTION_OR_LOW_FOCUS: (
        ReasonCategory.PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL
    ),
    QuestionReason.POOR_PHYSICAL_CONDITION: (
        ReasonCategory.PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL
    ),
    QuestionReason.COGNITIVE_FATIGUE: (
        ReasonCategory.PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL
    ),
}


class QuestionCountMismatchDict(TypedDict):
    subject_id: str
    response_status: str
    expected: int
    actual: int
    missing: int


class TooManyQuestionAnalysesDetailsDict(TypedDict):
    subject_id: str
    response_status: str
    max_allowed: int
    actual: int


class SubjectReportDict(TypedDict):
    subject_id: str
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    percentage: float
    questions_requiring_analysis: int
    reason_distribution: dict[QuestionReason, int]
    category_distribution: dict[str, int]
    section_distribution: dict[str, int]
    most_frequent_reason: str | None
    most_frequent_section_id: str | None


class ExamReportSummaryDict(TypedDict):
    subject_count: int
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    questions_requiring_analysis: int


class ExamReportDataDict(TypedDict):
    provider: str
    title: str
    summary: ExamReportSummaryDict
    subjects: list[SubjectReportDict]
    reason_distribution: dict[QuestionReason, int]
    category_distribution: dict[str, int]
    section_distribution: dict[str, int]
