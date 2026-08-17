from typing import Annotated

from pydantic import BaseModel, Field

from src.shared.utils import StrippedStr

from ....domain import UserId


class RegisterIn(BaseModel):
    first_name: Annotated[StrippedStr, Field(max_length=255)]
    last_name: Annotated[StrippedStr, Field(max_length=255)]
    password: Annotated[StrippedStr, Field(min_length=8, max_length=72)]
    phone_number: Annotated[StrippedStr, Field(max_length=13)]


class RegisterOut(BaseModel):
    user_id: UserId


class LoginIn(BaseModel):
    phone_number: Annotated[StrippedStr, Field(max_length=13)]
    password: Annotated[str, Field(max_length=72)]


class LoginOut(BaseModel):
    access_token: str


class RefreshOut(BaseModel):
    access_token: str


class VerifyOTPIn(BaseModel):
    code: Annotated[str, Field(pattern=r"^\d{4,10}$")]


class VerifyOTPOut(BaseModel):
    user_id: UserId


class ResendOTPIn(BaseModel):
    phone_number: Annotated[StrippedStr, Field(max_length=13)]
