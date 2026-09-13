from dataclasses import dataclass
from datetime import datetime

from . import errors
from .types import FeedbackId, FeedbackUserId


def _normalize_text(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise errors.InvalidFeedback("feedback text is required")
    if len(normalized) > 4000:
        raise errors.InvalidFeedback("feedback text is too long")
    return normalized


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise errors.InvalidFeedback(
            "feedback timestamps must be timezone-aware UTC"
        )


@dataclass(frozen=True, kw_only=True)
class FeedbackSubmission:
    feedback_id: FeedbackId
    user_id: FeedbackUserId | None
    text: str
    created_at: datetime

    def __post_init__(self) -> None:
        _validate_utc(self.created_at)
        object.__setattr__(self, "text", _normalize_text(self.text))
