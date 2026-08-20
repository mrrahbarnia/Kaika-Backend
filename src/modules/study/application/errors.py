from uuid import UUID

from src.shared.const import MessageError


class StudyApplicationError(MessageError):
    default_message = "study operation failed"


class StudyRoomNotFound(StudyApplicationError):
    default_message = "study room not found"


class StudySessionNotFound(StudyApplicationError):
    default_message = "study session not found"


class StudySessionReflectionNotFound(StudyApplicationError):
    default_message = "study session reflection not found"


class StudyAccessDenied(StudyApplicationError):
    default_message = "study access denied"


class UnknownOrInactiveCategories(StudyApplicationError):
    default_message = "one or more categories are unknown or inactive"

    def __init__(self, category_ids: frozenset[UUID]) -> None:
        self.category_ids = category_ids
        values = ", ".join(sorted(str(category_id) for category_id in category_ids))
        super().__init__(f"unknown or inactive category IDs: {values}")
