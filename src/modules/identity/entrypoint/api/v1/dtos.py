from typing import Annotated, Literal

from pydantic import BaseModel, Field

from src.core.config import ENVS
from src.shared.utils import StrippedStr

from ....domain import UserId


class RegisterIn(BaseModel):
    first_name: Annotated[StrippedStr, Field(max_length=255)]
    last_name: Annotated[StrippedStr, Field(max_length=255)]
    password: Annotated[StrippedStr, Field(min_length=8, max_length=72)]
    phone_number: Annotated[StrippedStr, Field(max_length=13)]
    role: Literal["user", "counselor"]
    referral_code: (
        Annotated[
            StrippedStr,
            Field(
                min_length=ENVS.VALIDATION.USER_INVITATION_CODE_LENGTH,
                max_length=ENVS.VALIDATION.USER_INVITATION_CODE_LENGTH,
            ),
        ]
        | None
    ) = None


class RegisterOut(BaseModel):
    user_id: UserId


class StartRegistrationIn(BaseModel):
    phone_number: Annotated[StrippedStr, Field(max_length=13)]
    password: Annotated[StrippedStr, Field(min_length=8, max_length=72)]


class RegistrationProgressOut(BaseModel):
    next_action: Literal["verify_phone", "complete_profile"]
    password_updated: bool = False


class CompleteRegistrationIn(BaseModel):
    avatar: Annotated[StrippedStr, Field(max_length=100)]
    first_name: Annotated[StrippedStr, Field(max_length=255)]
    last_name: Annotated[StrippedStr, Field(max_length=255)]
    role: Literal["student", "counselor"]
    education_level: Annotated[StrippedStr, Field(max_length=100)] | None = None
    grade_level: Annotated[StrippedStr, Field(max_length=100)] | None = None
    referral_code: (
        Annotated[
            StrippedStr,
            Field(
                min_length=ENVS.VALIDATION.USER_INVITATION_CODE_LENGTH,
                max_length=ENVS.VALIDATION.USER_INVITATION_CODE_LENGTH,
            ),
        ]
        | None
    ) = None


class CompleteRegistrationOut(BaseModel):
    user_id: UserId
    access_token: Annotated[
        str,
        Field(
            description="Bearer access token; the refresh token is set as an HTTP-only cookie."
        ),
    ]


class LoginIn(BaseModel):
    phone_number: Annotated[StrippedStr, Field(max_length=13)]
    password: Annotated[str, Field(max_length=72)]


class LoginOut(BaseModel):
    access_token: Annotated[
        str,
        Field(
            description="Bearer access token; the refresh token is set as an HTTP-only cookie."
        ),
    ]


class RefreshOut(BaseModel):
    access_token: Annotated[
        str,
        Field(
            description="Rotated bearer access token; a new refresh cookie is also set."
        ),
    ]


class VerifyOTPIn(BaseModel):
    code: Annotated[str, Field(pattern=r"^\d{4,10}$")]


class VerifyOTPOut(BaseModel):
    user_id: UserId


class ResendOTPIn(BaseModel):
    phone_number: Annotated[StrippedStr, Field(max_length=13)]


class InvitationSummaryOut(BaseModel):
    invitation_code: Annotated[
        str,
        Field(description="Reusable registration referral code owned by the account."),
    ]
    activated_invite_count: Annotated[
        int,
        Field(description="Number of referred accounts that completed OTP activation."),
    ]


class StudentLookupIn(BaseModel):
    phone_number: Annotated[StrippedStr, Field(max_length=13)]


class StudentLookupOut(BaseModel):
    user_id: UserId
    first_name: str
    last_name: str
