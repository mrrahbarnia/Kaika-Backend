from src.shared.const import DomainError


class InvalidCategoryName(DomainError):
    pass


class CategoryArchivedError(DomainError):
    pass
