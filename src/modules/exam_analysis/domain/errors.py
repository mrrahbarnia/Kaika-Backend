from src.shared.const import DomainError

from . import types


class ExamAnalysisDomainError(DomainError):
    default_message = "exam analysis domain rule violated"


class InvalidExamAnalysisTitle(ExamAnalysisDomainError):
    default_message = "exam analysis title cannot be blank"


class InvalidExamDate(ExamAnalysisDomainError):
    default_message = "exam date cannot be in the future"


class InvalidSubjectResult(ExamAnalysisDomainError):
    default_message = "invalid subject result data"


class InvalidQuestionAnalysis(ExamAnalysisDomainError):
    default_message = "invalid question analysis data"


class TooManyQuestionAnalysesForResponseState(ExamAnalysisDomainError):
    default_message = (
        "question analyses count exceeds allowed total for response status"
    )

    def __init__(
        self,
        message: str | None = None,
        *,
        details: types.TooManyQuestionAnalysesDetailsDict | None = None,
    ) -> None:
        super().__init__(message)
        self.details: types.TooManyQuestionAnalysesDetailsDict | None = details


class ExamAnalysisIncomplete(ExamAnalysisDomainError):
    default_message = "exam analysis is incomplete"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: list[types.QuestionCountMismatchDict] | None = None,
    ) -> None:
        super().__init__(message)
        self.details: list[types.QuestionCountMismatchDict] | None = details


class ExamAnalysisAlreadyCompleted(ExamAnalysisDomainError):
    default_message = "exam analysis is already completed"


class ExamAnalysisCannotBeModified(ExamAnalysisDomainError):
    default_message = "only draft exam analyses can be modified"


class ExamAnalysisDraftAlreadyExists(ExamAnalysisDomainError):
    default_message = "student already has an active draft exam analysis"


class ExamAnalysisWindowNotFound(ExamAnalysisDomainError):
    default_message = "no active period window configured for exam date"


class ExamAnalysisQuotaExceeded(ExamAnalysisDomainError):
    default_message = "exam creation limit for period has been reached"


class InvalidExamComparison(ExamAnalysisDomainError):
    default_message = "invalid exam comparison selection"


class ExamComparisonRequiresCompletedAnalyses(ExamAnalysisDomainError):
    default_message = "only completed exam analyses can be compared"


class InvalidPeriodWindow(ExamAnalysisDomainError):
    default_message = (
        "period window start_date must be less than or equal to end_date and "
        "max_exams must be positive"
    )


class PeriodWindowOverlap(ExamAnalysisDomainError):
    default_message = "period window overlaps with an existing window"
