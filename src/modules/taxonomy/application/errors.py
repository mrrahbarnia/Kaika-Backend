from src.shared.const import DomainError


class TaxonomyAccessDenied(DomainError):
    pass


class CategoryNotFound(DomainError):
    pass


class DuplicateCategoryName(DomainError):
    pass
