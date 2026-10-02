from src.shared.const import DomainError


class InvalidCatalogManifest(DomainError):
    default_message = "catalog item manifest is invalid"


class CatalogStructureChanged(DomainError):
    default_message = "catalog item parent relationships are immutable"


class InvalidInstructorManifest(DomainError):
    default_message = "instructor manifest is invalid"


class InvalidResourceManifest(DomainError):
    default_message = "resource manifest is invalid"


class InvalidCurriculumManifest(DomainError):
    default_message = "academic curriculum manifest is invalid"
