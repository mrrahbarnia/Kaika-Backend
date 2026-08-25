from src.shared.const import MessageError


class StudyApplicationError(MessageError):
    default_message = "study operation failed"


class StudyRoomNotFound(StudyApplicationError):
    default_message = "study room not found"


class StudySessionNotFound(StudyApplicationError):
    default_message = "study session not found"


class StudyCatalogNotFound(StudyApplicationError):
    default_message = "learning catalog item not found"


class StudySessionReflectionNotFound(StudyApplicationError):
    default_message = "study session reflection not found"


class StudyAccessDenied(StudyApplicationError):
    default_message = "study access denied"
