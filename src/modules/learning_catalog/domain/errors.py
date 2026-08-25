from src.shared.const import DomainError


class InvalidCatalogManifest(DomainError):
    default_message = "learning catalog manifest is invalid"


class CatalogStructureChanged(DomainError):
    default_message = "learning catalog parent relationships are immutable"
