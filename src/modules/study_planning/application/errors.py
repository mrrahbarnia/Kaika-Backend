from src.shared.const import MessageError


class StudyPlanningApplicationError(MessageError):
    default_message = "study planning operation failed"


class StudyPlanningAccessDenied(StudyPlanningApplicationError):
    default_message = "study planning access denied"


class StudyPlanNotFound(StudyPlanningApplicationError):
    default_message = "study plan was not found"


class StudyPlanAlreadyExists(StudyPlanningApplicationError):
    default_message = "study plan already exists for this source and date"


class FavoriteStudyPlanNotFound(StudyPlanningApplicationError):
    default_message = "favorite study plan was not found"


class FavoriteStudyPlanLimitReached(StudyPlanningApplicationError):
    default_message = "the favorite study plan limit has been reached"


class StudyPlanCatalogNotFound(StudyPlanningApplicationError):
    default_message = "a learning directory catalog item was not found"


class StudyPlanDirectoryReferenceNotFound(StudyPlanningApplicationError):
    default_message = "a learning directory resource or instructor was not found"


class StudyPlanReportTargetNotFound(StudyPlanningApplicationError):
    default_message = "the study plan report target was not found"


class StudyPlanReportContentInvalid(StudyPlanningApplicationError):
    default_message = "study plan report content is invalid"


class StudyPlanReportConflict(StudyPlanningApplicationError):
    default_message = "the study plan report cannot be written in its current state"
