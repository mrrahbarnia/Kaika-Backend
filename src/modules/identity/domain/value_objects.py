import re
from dataclasses import dataclass

from .errors import InvalidPassword, InvalidPhoneNumber, InvalidUserData

_LOCAL_PHONE = re.compile(r"^09\d{9}$")
_COUNTRY_PHONE = re.compile(r"^(?:\+?98)9\d{9}$")
_INVITATION_CODE = re.compile(r"^[A-Z0-9]{12}$")


@dataclass(frozen=True)
class PhoneNumber:
    value: str

    def __post_init__(self) -> None:
        raw = self.value.strip()

        if _LOCAL_PHONE.fullmatch(raw):
            canonical = f"+98{raw[1:]}"

        elif _COUNTRY_PHONE.fullmatch(raw):
            canonical = f"+{raw.removeprefix('+')}"

        else:
            raise InvalidPhoneNumber("invalid Iranian mobile number")

        object.__setattr__(self, "value", canonical)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True)
class InvitationCode:
    value: str

    def __post_init__(self) -> None:
        normalized = self.value.strip().upper()

        if not _INVITATION_CODE.fullmatch(normalized):
            raise InvalidUserData("invalid invitation code")

        object.__setattr__(self, "value", normalized)

    def __str__(self) -> str:
        return self.value


def normalize_name(value: str, *, field: str) -> str:
    normalized = value.strip()
    if not normalized or len(normalized) > 255:
        raise InvalidUserData(f"{field} must contain between 1 and 255 characters")

    return normalized


def validate_password(value: str) -> None:
    if len(value) < 8:
        raise InvalidPassword("password must contain at least 8 characters")

    if len(value.encode("utf-8")) > 72:
        raise InvalidPassword("password must not exceed 72 UTF-8 bytes")
