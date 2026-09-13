from datetime import datetime

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from .. import domain


class FeedbackSubmissionModel(BaseModel):
    __tablename__ = "feedback_submissions"
    __table_args__ = (
        sa.CheckConstraint(
            "char_length(text) BETWEEN 1 AND 4000",
            name="ck_feedback_submission_text_length",
        ),
        sa.Index(
            "ix_feedback_submission_page",
            sa.column("created_at", sa.DateTime(timezone=True)).desc(),
            sa.column("id", sa.Uuid(as_uuid=True)).desc(),
        ),
    )

    id: so.Mapped[domain.FeedbackId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    user_id: so.Mapped[domain.FeedbackUserId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    text: so.Mapped[str] = so.mapped_column(sa.Text)
    created_at: so.Mapped[datetime]
