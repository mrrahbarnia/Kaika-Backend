from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from src.shared.utils import StrippedStr

from .... import domain


class CreateFeedbackIn(BaseModel):
    text: Annotated[StrippedStr, Field(min_length=1, max_length=4000)]


class FeedbackOut(BaseModel):
    feedback_id: domain.FeedbackId
    user_id: domain.FeedbackUserId | None
    text: str
    created_at: datetime


class FeedbackPageOut(BaseModel):
    items: tuple[FeedbackOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(description="Opaque cursor for the next page; null on the last page."),
    ]
