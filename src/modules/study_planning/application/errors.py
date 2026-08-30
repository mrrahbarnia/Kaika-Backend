from src.shared.const import MessageError


class StudyPlanningApplicationError(MessageError):
    default_message = "study planning operation failed"


class StudyPlanningAccessDenied(StudyPlanningApplicationError):
    default_message = "study planning access denied"


class StudyPlanNotFound(StudyPlanningApplicationError):
    default_message = "study plan was not found"


class StudyPlanAlreadyExists(StudyPlanningApplicationError):
    default_message = "study plan already exists for this source and date"


class StudyPlanCatalogNotFound(StudyPlanningApplicationError):
    default_message = "a learning directory catalog item was not found"


class StudyPlanDirectoryReferenceNotFound(StudyPlanningApplicationError):
    default_message = "a learning directory resource or instructor was not found"
