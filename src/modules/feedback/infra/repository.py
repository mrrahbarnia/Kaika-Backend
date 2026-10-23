from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import FeedbackSubmissionModel


class FeedbackRepository:
    async def add(
        self,
        session: AsyncSession,
        submission: domain.FeedbackSubmission,
    ) -> None:
        """
        INSERT INTO feedback_submissions (id, user_id, text, created_at)
        VALUES (:id, :user_id, :text, :created_at);
        """
        await session.execute(
            sa.insert(FeedbackSubmissionModel).values(
                {
                    FeedbackSubmissionModel.id: submission.feedback_id,
                    FeedbackSubmissionModel.user_id: submission.user_id,
                    FeedbackSubmissionModel.text: submission.text,
                    FeedbackSubmissionModel.created_at: submission.created_at,
                }
            )
        )

    async def list_newest(
        self,
        session: AsyncSession,
        *,
        cursor: tuple[datetime, domain.FeedbackId] | None,
        limit: int,
    ) -> list[domain.FeedbackSubmission]:
        """
        -- Without cursor:
        SELECT
            feedback_submissions.id,
            feedback_submissions.user_id,
            feedback_submissions.text,
            feedback_submissions.created_at
        FROM feedback_submissions
        ORDER BY feedback_submissions.created_at DESC, feedback_submissions.id DESC
        LIMIT :limit;

        -- With cursor:
        SELECT
            feedback_submissions.id,
            feedback_submissions.user_id,
            feedback_submissions.text,
            feedback_submissions.created_at
        FROM feedback_submissions
        WHERE (feedback_submissions.created_at, feedback_submissions.id) < (:cursor_created_at, :cursor_id)
        ORDER BY feedback_submissions.created_at DESC, feedback_submissions.id DESC
        LIMIT :limit;
        """
        statement = sa.select(FeedbackSubmissionModel)
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(
                    FeedbackSubmissionModel.created_at,
                    FeedbackSubmissionModel.id,
                )
                < cursor
            )
        models = (
            await session.scalars(
                statement.order_by(
                    FeedbackSubmissionModel.created_at.desc(),
                    FeedbackSubmissionModel.id.desc(),
                ).limit(limit)
            )
        ).all()
        return [
            domain.FeedbackSubmission(
                feedback_id=model.id,
                user_id=model.user_id,
                text=model.text,
                created_at=model.created_at,
            )
            for model in models
        ]
