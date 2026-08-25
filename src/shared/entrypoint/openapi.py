from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, Field


class HTTPErrorResponse(BaseModel):
    """Application error envelope returned by registered exception handlers."""

    success: Literal[False] = False
    message: str
    data: str | dict[str, str] | None = None


class ValidationErrorDetail(BaseModel):
    """Location and reason for one FastAPI request-validation failure."""

    loc: list[str | int]
    msg: str
    type: str


def _empty_validation_error_details() -> list[ValidationErrorDetail]:
    return []


class HTTPValidationErrorResponse(BaseModel):
    """FastAPI's default request-validation response."""

    detail: list[ValidationErrorDetail] = Field(
        default_factory=_empty_validation_error_details
    )


def documented_errors(
    descriptions: Mapping[int, str],
    *,
    validation: bool = True,
) -> dict[int | str, dict[str, Any]]:
    """Build OpenAPI response entries for an endpoint's declared failures."""

    responses: dict[int | str, dict[str, Any]] = {
        code: {"model": HTTPErrorResponse, "description": description}
        for code, description in descriptions.items()
    }
    if validation:
        responses[422] = {
            "model": HTTPValidationErrorResponse,
            "description": "Request validation failed.",
        }
    return responses
