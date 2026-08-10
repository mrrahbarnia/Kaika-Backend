from dataclasses import dataclass
from enum import StrEnum, auto
from typing import Any, Self


class ErrorCode(StrEnum):
    NOT_FOUND = auto()
    VALIDATION_ERROR = auto()
    ALREADY_EXIST = auto()
    INTERNAL_ERROR = auto()
    FORBIDDEN = auto()


@dataclass(frozen=True)
class Error:
    code: ErrorCode
    message: str
    details: Any | None = None

    @classmethod
    def forbidden(cls, message: str) -> Self:
        return cls(code=ErrorCode.FORBIDDEN, message=message)

    @classmethod
    def already_exist(
        cls,
        entity: str,
        duplicated_field: str | None = None,
        duplicated_value: str | None = None,
    ) -> Self:
        return cls(
            code=ErrorCode.ALREADY_EXIST,
            message=f"{entity} with {duplicated_field} {duplicated_value} already exist",
            details={"field": duplicated_field, "value": duplicated_value},
        )

    @classmethod
    def validation_error(cls, message: str) -> Self:
        return cls(code=ErrorCode.VALIDATION_ERROR, message=message)

    @classmethod
    def not_found(cls, entity: str, field_name: str, field_value: Any) -> Self:
        return cls(
            code=ErrorCode.NOT_FOUND,
            message=f"{entity} with {field_name} {field_value} not found",
            details={"field": field_name, "value": field_value},
        )

    @classmethod
    def internal_error(
        cls,
        details: Any,
        message: str = "Something went wrong.",
    ) -> Self:
        return cls(code=ErrorCode.INTERNAL_ERROR, message=message, details=details)
