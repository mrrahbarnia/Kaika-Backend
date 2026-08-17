from src.shared.const import DomainError


class InvalidUserData(DomainError):
    pass


class InvalidPhoneNumber(DomainError):
    pass


class InvalidPassword(DomainError):
    pass


class OTPNotAllowed(DomainError):
    pass
