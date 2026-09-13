from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from .. import domain
from ..infra import FeedbackRepository
from .models import CreateFeedbackCommand, FeedbackView


def _view(submission: domain.FeedbackSubmission) -> FeedbackView:
    return FeedbackView(
        feedback_id=submission.feedback_id,
        user_id=submission.user_id,
        text=submission.text,
        created_at=submission.created_at,
    )


class FeedbackService:
    def __init__(
        self,
        *,
        repo: FeedbackRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def create(self, command: CreateFeedbackCommand) -> FeedbackView:
        submission = domain.FeedbackSubmission(
            feedback_id=domain.FeedbackId(uuid7()),
            user_id=command.user_id,
            text=command.text,
            created_at=datetime.now(UTC),
        )
        async with self._session_maker.begin() as session:
            await self._repo.add(session, submission)
        return _view(submission)
