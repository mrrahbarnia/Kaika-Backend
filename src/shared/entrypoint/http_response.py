from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class HTTPResponse[T](BaseModel):
    success: bool
    message: str
    data: T | None = None
