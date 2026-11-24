from src.shared.const import MessageError


class ExamAnalysisApplicationError(MessageError):
    default_message = "exam analysis application error"


class ExamAnalysisNotFound(ExamAnalysisApplicationError):
    default_message = "exam analysis not found"


class ExamSeasonNotFound(ExamAnalysisApplicationError):
    default_message = "exam season not found"


class ScheduledExamNotFound(ExamAnalysisApplicationError):
    default_message = "scheduled exam not found"


class SubjectResultNotFound(ExamAnalysisApplicationError):
    default_message = "subject result not found"


class ExamAnalysisVersionConflict(ExamAnalysisApplicationError):
    default_message = "exam analysis version conflict"


class ExamAnalysisAccessDenied(ExamAnalysisApplicationError):
    default_message = "exam analysis access denied"


class ExamAnalysisCatalogItemNotFound(ExamAnalysisApplicationError):
    default_message = "a referenced learning catalog item was not found"


class ExamAnalysisReportNotFound(ExamAnalysisApplicationError):
    default_message = "exam analysis report not found"
