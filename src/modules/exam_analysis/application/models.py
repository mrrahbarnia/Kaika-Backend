from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum, auto
from typing import Any, Generic, TypeVar

from .. import domain


@dataclass(frozen=True, kw_only=True)
class ActorContext:
    user_id: domain.UserId
    is_platform_admin: bool = False
    is_student: bool = True
    is_counselor: bool = False


# ============================== Commands ==============================


@dataclass(frozen=True, kw_only=True)
class CreateExamAnalysisCommand:
    title: str
    exam_date: date


@dataclass(frozen=True, kw_only=True)
class UpsertSubjectResultCommand:
    exam_analysis_id: domain.ExamAnalysisId
    subject_id: domain.SubjectId
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    version: int


@dataclass(frozen=True, kw_only=True)
class DeleteSubjectResultCommand:
    exam_analysis_id: domain.ExamAnalysisId
    subject_id: domain.SubjectId
    version: int


@dataclass(frozen=True, kw_only=True)
class QuestionAnalysisInput:
    question_number: int
    topic_id: domain.TopicId
    response_status: domain.ResponseStatus
    reason: domain.QuestionReason
    solution_understanding: domain.SolutionUnderstanding


@dataclass(frozen=True, kw_only=True)
class UpsertQuestionAnalysesCommand:
    exam_analysis_id: domain.ExamAnalysisId
    subject_id: domain.SubjectId
    version: int
    questions: list[QuestionAnalysisInput]


@dataclass(frozen=True, kw_only=True)
class CompleteExamAnalysisCommand:
    exam_analysis_id: domain.ExamAnalysisId
    version: int | None = None


@dataclass(frozen=True, kw_only=True)
class UpdateExamAnalysisDraftCommand:
    exam_analysis_id: domain.ExamAnalysisId
    version: int
    title: str | None = None
    exam_date: date | None = None


@dataclass(frozen=True, kw_only=True)
class DeleteExamAnalysisDraftCommand:
    exam_analysis_id: domain.ExamAnalysisId


@dataclass(frozen=True, kw_only=True)
class CreatePeriodWindowCommand:
    start_date: date
    end_date: date
    max_exams: int


class StudentExamAnalysisStatus(StrEnum):
    DRAFT = auto()
    PROCESSING = auto()
    COMPLETED = auto()


class ExamAnalysisReadFilter(StrEnum):
    ALL = auto()
    READ = auto()
    UNREAD = auto()
    UNASSIGNED = auto()


@dataclass(frozen=True, kw_only=True)
class ExamDateRange:
    start_date: date
    end_date: date

    def __post_init__(self) -> None:
        if self.start_date > self.end_date:
            raise ValueError("period start date must not be after end date")


def to_student_exam_analysis_status(
    status: domain.ExamAnalysisStatus,
) -> StudentExamAnalysisStatus:
    if status is domain.ExamAnalysisStatus.FAILED:
        return StudentExamAnalysisStatus.PROCESSING
    return StudentExamAnalysisStatus(status.value)


# ============================== Views ==============================


@dataclass(frozen=True, kw_only=True)
class QuestionAnalysisView:
    id: domain.QuestionAnalysisId
    question_number: int
    topic_id: domain.TopicId
    response_status: domain.ResponseStatus
    reason: domain.QuestionReason
    solution_understanding: domain.SolutionUnderstanding
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class SubjectResultView:
    id: domain.SubjectResultId
    subject_id: domain.SubjectId
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    created_at: datetime
    updated_at: datetime
    questions: list[QuestionAnalysisView]


@dataclass(frozen=True, kw_only=True)
class SubjectQuestionView:
    id: domain.QuestionAnalysisId
    question_number: int
    topic_id: domain.TopicId
    response_status: domain.ResponseStatus
    reason: domain.QuestionReason
    solution_understanding: domain.SolutionUnderstanding
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class SubjectQuestionDetailView:
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    created_at: datetime
    questions: tuple[SubjectQuestionView, ...]


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisDetailView:
    id: domain.ExamAnalysisId
    student_id: domain.UserId
    title: str
    exam_date: date
    status: StudentExamAnalysisStatus
    version: int
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    subjects: list[SubjectResultView]


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisSummaryView:
    id: domain.ExamAnalysisId
    title: str
    status: StudentExamAnalysisStatus
    exam_date: date


@dataclass(frozen=True, kw_only=True)
class CounselorExamAnalysisSummaryView:
    id: domain.ExamAnalysisId
    title: str
    status: StudentExamAnalysisStatus
    exam_date: date
    read_status: domain.CounselorExamReadStatus


@dataclass(frozen=True, kw_only=True)
class StudentUnreadExamAnalysisStatusView:
    student_id: domain.UserId
    has_unread_exam_analysis: bool


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisReportView:
    exam_analysis_id: domain.ExamAnalysisId
    student_id: domain.UserId
    exam_date: date
    report_data: dict[str, Any]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class ExamComparisonExamView:
    exam_analysis_id: domain.ExamAnalysisId
    title: str
    exam_date: date


@dataclass(frozen=True, kw_only=True)
class ExamComparisonPointView:
    exam_analysis_id: domain.ExamAnalysisId
    percentage: float


@dataclass(frozen=True, kw_only=True)
class ExamComparisonSeriesView:
    subject_id: domain.SubjectId
    points: tuple[ExamComparisonPointView, ...]


@dataclass(frozen=True, kw_only=True)
class ExamComparisonView:
    student_id: domain.UserId
    exams: tuple[ExamComparisonExamView, ...]
    series: tuple[ExamComparisonSeriesView, ...]


def to_exam_analysis_detail_view(
    analysis: domain.ExamAnalysis,
) -> ExamAnalysisDetailView:
    subject_views: list[SubjectResultView] = []
    # Deterministic order: sort subjects by subject_id
    sorted_subjects = sorted(
        analysis.subjects.values(), key=lambda s: str(s.subject_id)
    )

    for subj in sorted_subjects:
        sorted_questions = sorted(
            subj.questions.values(), key=lambda q: q.question_number
        )
        q_views = [
            QuestionAnalysisView(
                id=q.id,
                question_number=q.question_number,
                topic_id=q.topic_id,
                response_status=q.response_status,
                reason=q.reason,
                solution_understanding=q.solution_understanding,
                created_at=q.created_at,
                updated_at=q.updated_at,
            )
            for q in sorted_questions
        ]
        subject_views.append(
            SubjectResultView(
                id=subj.id,
                subject_id=subj.subject_id,
                total_questions=subj.total_questions,
                correct=subj.correct,
                wrong=subj.wrong,
                unanswered=subj.unanswered,
                uncertain_correct=subj.uncertain_correct,
                created_at=subj.created_at,
                updated_at=subj.updated_at,
                questions=q_views,
            )
        )

    return ExamAnalysisDetailView(
        id=analysis.id,
        student_id=analysis.student_id,
        title=analysis.title,
        exam_date=analysis.exam_date,
        status=to_student_exam_analysis_status(analysis.status),
        version=analysis.version,
        completed_at=analysis.completed_at,
        created_at=analysis.created_at,
        updated_at=analysis.updated_at,
        subjects=subject_views,
    )


@dataclass(frozen=True, kw_only=True)
class PeriodWindowView:
    id: domain.PeriodWindowId
    start_date: date
    end_date: date
    max_exams: int
    created_at: datetime
    updated_at: datetime


def to_period_window_view(window: domain.PeriodWindow) -> PeriodWindowView:
    return PeriodWindowView(
        id=window.id,
        start_date=window.start_date,
        end_date=window.end_date,
        max_exams=window.max_exams,
        created_at=window.created_at,
        updated_at=window.updated_at,
    )


T = TypeVar("T")


@dataclass(frozen=True)
class CursorPage(Generic[T]):
    items: tuple[T, ...]
    next_cursor: str | None
