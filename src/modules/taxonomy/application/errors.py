from src.shared.const import MessageError


class TaxonomyApplicationError(MessageError):
    default_message = "taxonomy operation failed"


class TaxonomyAccessDenied(TaxonomyApplicationError):
    default_message = "taxonomy access denied"


class CategoryNotFound(TaxonomyApplicationError):
    default_message = "category not found"


class DuplicateCategoryName(TaxonomyApplicationError):
    default_message = "category name already exists"
