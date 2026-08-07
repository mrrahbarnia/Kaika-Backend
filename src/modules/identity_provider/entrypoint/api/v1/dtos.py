from typing import Annotated

from pydantic import BaseModel, Field

from src.shared.utils import StrippedStr

from ....domain import UserID


class RegisterIn(BaseModel):
    first_name: Annotated[StrippedStr, Field(max_length=255)]
    last_name: Annotated[StrippedStr, Field(max_length=255)]
    # TODO - Added password regex later
    password: Annotated[StrippedStr, Field(max_length=255)]
    # TODO - Added phone_number regex later
    phone_number: Annotated[StrippedStr, Field(max_length=255)]


class RegisterOut(BaseModel):
    user_id: UserID
