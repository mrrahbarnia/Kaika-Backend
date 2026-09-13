from dataclasses import dataclass
from datetime import datetime

from .. import domain


@dataclass(frozen=True, kw_only=True)
class CreateFeedbackCommand:
    text: str
    user_id: domain.FeedbackUserId | None


@dataclass(frozen=True, kw_only=True)
class FeedbackView:
    feedback_id: domain.FeedbackId
    user_id: domain.FeedbackUserId | None
    text: str
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class FeedbackPage:
    items: tuple[FeedbackView, ...]
    next_cursor: str | None
