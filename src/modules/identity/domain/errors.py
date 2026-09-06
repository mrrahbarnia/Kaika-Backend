from src.shared.const import DomainError


class InvalidUserData(DomainError):
    default_message = "invalid user data"


class InvalidPhoneNumber(DomainError):
    default_message = "invalid phone number"


class InvalidPassword(DomainError):
    default_message = "invalid password"
