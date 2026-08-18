from src.shared.const import DomainError


class InvalidCategoryName(DomainError):
    default_message = "invalid category name"


class CategoryArchivedError(DomainError):
    default_message = "category is archived"
