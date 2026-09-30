from typing import Any

from src.shared.const import DomainError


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
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.details: dict[str, Any] | None = details


class ExamAnalysisIncomplete(ExamAnalysisDomainError):
    default_message = "exam analysis is incomplete"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.details: list[dict[str, Any]] | None = details


class CompletedAnalysisWouldBecomeInvalid(ExamAnalysisDomainError):
    default_message = "correction would invalidate completed analysis invariants"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.details: list[dict[str, Any]] | None = details


class ExamAnalysisAlreadyCompleted(ExamAnalysisDomainError):
    default_message = "exam analysis is already completed"


class ExamAnalysisCannotBeModified(ExamAnalysisDomainError):
    default_message = "only draft exam analyses can be updated or deleted"


class ExamAnalysisDraftAlreadyExists(ExamAnalysisDomainError):
    default_message = "student already has an active draft exam analysis"


class ExamAnalysisWindowNotFound(ExamAnalysisDomainError):
    default_message = "no active period window configured for exam date"


class ExamAnalysisQuotaExceeded(ExamAnalysisDomainError):
    default_message = "exam creation limit for period has been reached"


class InvalidPeriodWindow(ExamAnalysisDomainError):
    default_message = (
        "period window start_date must be less than or equal to end_date and "
        "max_exams must be positive"
    )


class PeriodWindowOverlap(ExamAnalysisDomainError):
    default_message = "period window overlaps with an existing window"

