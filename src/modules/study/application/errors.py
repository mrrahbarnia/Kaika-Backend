from uuid import UUID

from src.shared.const import DomainError


class StudyRoomNotFound(DomainError):
    pass


class StudySessionNotFound(DomainError):
    pass


class StudyAccessDenied(DomainError):
    pass


class UnknownOrInactiveCategories(DomainError):
    def __init__(self, category_ids: frozenset[UUID]) -> None:
        self.category_ids = category_ids
        values = ", ".join(sorted(str(category_id) for category_id in category_ids))
        super().__init__(f"unknown or inactive category IDs: {values}")
