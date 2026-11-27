from src.shared.const import DomainError


class InsightDomainError(DomainError):
    default_message = "an insight domain error occurred"


class InvalidReportStatusTransitionError(InsightDomainError):
    default_message = "the requested report status transition is invalid"


class ReportImmutableError(InsightDomainError):
    default_message = "reports in terminal status cannot be modified"


class InvalidPeriodWindowError(InsightDomainError):
    default_message = (
        "period dates are invalid or shorter than the minimum allowed window"
    )


class OverlappingGenerationPeriodError(InsightDomainError):
    default_message = (
        "a report generation run already exists for an overlapping period"
    )


class EmptyExamAnalysisListError(InsightDomainError):
    default_message = "an insight report requires at least one exam analysis"


class InvalidPrescriptionTargetError(InsightDomainError):
    default_message = "prescription target block count must be greater than zero"


class PatternAlreadyResolvedError(InsightDomainError):
    default_message = "a resolved pattern cannot be modified"


class InvalidReportEvidenceError(InsightDomainError):
    default_message = "report evidence payload is invalid"


class InvalidPatternScopeSubjectError(InsightDomainError):
    default_message = "pattern subject identifier is inconsistent with its catalog scope"
