from src.shared.const import DomainError


class InsightDomainError(DomainError):
    default_message = "an insight domain error occurred"


class InvalidReportStatusTransitionError(InsightDomainError):
    default_message = "the requested report status transition is invalid"


class ReportImmutableError(InsightDomainError):
    default_message = "reports in terminal status cannot be modified"


class InvalidPeriodWindowError(InsightDomainError):
    default_message = "period start date must be before or equal to period end date"


class EmptyExamAnalysisListError(InsightDomainError):
    default_message = "an insight report requires at least one exam analysis"


class InvalidPrescriptionTargetError(InsightDomainError):
    default_message = "prescription target block count must be greater than zero"


class PatternAlreadyResolvedError(InsightDomainError):
    default_message = "a resolved pattern cannot be modified"


class InvalidReportEvidenceError(InsightDomainError):
    default_message = "report evidence payload is invalid"

