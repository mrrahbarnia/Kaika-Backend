import base64
import binascii
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import FeedbackRepository
from .models import FeedbackPage, FeedbackView


def _encode_cursor(timestamp: datetime, identifier: UUID) -> str:
    raw = f"{timestamp.isoformat()}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(value: str | None) -> tuple[datetime, UUID] | None:
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        timestamp_value, identifier_value = raw.split("|", maxsplit=1)
        timestamp = datetime.fromisoformat(timestamp_value)
        identifier = UUID(identifier_value)
    except (binascii.Error, ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid feedback pagination cursor") from error
    offset = timestamp.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise ValueError("invalid feedback pagination cursor")
    return timestamp, identifier


def _view(submission: domain.FeedbackSubmission) -> FeedbackView:
    return FeedbackView(
        feedback_id=submission.feedback_id,
        user_id=submission.user_id,
        text=submission.text,
        created_at=submission.created_at,
    )


class FeedbackQueryService:
    def __init__(
        self,
        *,
        repo: FeedbackRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def list_feedback(
        self,
        *,
        cursor: str | None,
        limit: int,
    ) -> FeedbackPage:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        decoded = _decode_cursor(cursor)
        typed_cursor = (
            (decoded[0], domain.FeedbackId(decoded[1]))
            if decoded is not None
            else None
        )
        async with self._session_maker() as session:
            submissions = await self._repo.list_newest(
                session,
                cursor=typed_cursor,
                limit=limit + 1,
            )
        visible = submissions[:limit]
        next_cursor = (
            _encode_cursor(visible[-1].created_at, visible[-1].feedback_id)
            if len(submissions) > limit
            else None
        )
        return FeedbackPage(
            items=tuple(_view(submission) for submission in visible),
            next_cursor=next_cursor,
        )
