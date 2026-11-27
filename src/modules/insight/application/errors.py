from src.shared.const import MessageError


class InsightApplicationError(MessageError):
    default_message = "an insight application error occurred"


class InsightAdminAccessDenied(InsightApplicationError):
    default_message = (
        "only platform administrators can manage insight report generation runs"
    )


class GenerationRunNotFound(InsightApplicationError):
    default_message = "the requested insight generation run was not found"


class ReportNotFound(InsightApplicationError):
    default_message = "the requested insight report was not found"


class ReportNotReady(InsightApplicationError):
    default_message = "the insight report is not ready for review"


class CounselorUnauthorized(InsightApplicationError):
    default_message = "counselor is not authorized to review this student report"


class StudentProfileNotFound(InsightApplicationError):
    default_message = "active student profile was not found"


class LLMSynthesisError(InsightApplicationError):
    default_message = "failed to synthesize report narrative"
