from src.shared.const import DomainError

from . import types


class ExamAnalysisDomainError(DomainError):
    default_message = "exam analysis domain rule violated"


class InvalidExamSeason(ExamAnalysisDomainError):
    default_message = "invalid exam season definition"


class ExamSeasonAlreadyExists(ExamAnalysisDomainError):
    default_message = "an exam season already exists for this kind and Jalali year"


class ExamSeasonCannotBeDeleted(ExamAnalysisDomainError):
    default_message = (
        "exam season cannot be deleted while active or referenced by scheduled exams"
    )


class ExamSeasonActivationConflict(ExamAnalysisDomainError):
    default_message = "concurrent exam season activation conflict; please retry"


class ScheduledExamSeasonInactive(ExamAnalysisDomainError):
    default_message = "exam analysis can only be created for the active exam season"


class InvalidScheduledExam(ExamAnalysisDomainError):
    default_message = "invalid scheduled exam definition"


class ScheduledExamAlreadyExists(ExamAnalysisDomainError):
    default_message = (
        "a scheduled exam already exists for this provider, curriculum, and date"
    )


class ScheduledExamImmutable(ExamAnalysisDomainError):
    default_message = (
        "scheduled exams whose date has already arrived or passed cannot be modified"
    )


class ScheduledExamInUse(ExamAnalysisDomainError):
    default_message = (
        "scheduled exam cannot be modified or deleted because student analyses exist"
    )


class ScheduledExamNotYetAvailable(ExamAnalysisDomainError):
    default_message = "exam analysis cannot be created before the scheduled exam date"


class ScheduledExamCurriculumMismatch(ExamAnalysisDomainError):
    default_message = (
        "scheduled exam does not belong to the student's active curriculum"
    )


class ExamAnalysisAlreadyExistsForScheduledExam(ExamAnalysisDomainError):
    default_message = "student already has an exam analysis for this scheduled exam"


class SubjectNotInScheduledExam(ExamAnalysisDomainError):
    default_message = "subject is not part of this scheduled exam"


class SectionNotInScheduledExam(ExamAnalysisDomainError):
    default_message = "section is not allowed for this scheduled exam subject"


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


class InvalidExamComparison(ExamAnalysisDomainError):
    default_message = "invalid exam comparison selection"


class ExamComparisonRequiresCompletedAnalyses(ExamAnalysisDomainError):
    default_message = "only completed exam analyses can be compared"
