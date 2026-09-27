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
