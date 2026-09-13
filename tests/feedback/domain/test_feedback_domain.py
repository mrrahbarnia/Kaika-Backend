from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from src.modules.feedback import domain

NOW = datetime(2026, 9, 13, 12, 0, tzinfo=UTC)


def _submission(
    *,
    text: str = "Useful feedback",
    user_id: domain.FeedbackUserId | None = None,
    created_at: datetime = NOW,
) -> domain.FeedbackSubmission:
    return domain.FeedbackSubmission(
        feedback_id=domain.FeedbackId(uuid4()),
        user_id=user_id,
        text=text,
        created_at=created_at,
    )


@pytest.mark.domain
def test_feedback_normalizes_text_and_accepts_anonymous_submission() -> None:
    submission = _submission(text="  Useful feedback\n")

    assert submission.text == "Useful feedback"
    assert submission.user_id is None


@pytest.mark.domain
def test_feedback_accepts_a_submitter_identifier() -> None:
    user_id = domain.FeedbackUserId(uuid4())

    assert _submission(user_id=user_id).user_id == user_id


@pytest.mark.domain
@pytest.mark.parametrize("text", ["", "   ", "x" * 4001])
def test_feedback_rejects_invalid_text(text: str) -> None:
    with pytest.raises(domain.InvalidFeedback):
        _submission(text=text)


@pytest.mark.domain
def test_feedback_rejects_non_utc_timestamps() -> None:
    with pytest.raises(domain.InvalidFeedback):
        _submission(created_at=NOW.astimezone(timezone(timedelta(hours=1))))


@pytest.mark.domain
def test_feedback_rejects_naive_timestamps() -> None:
    with pytest.raises(domain.InvalidFeedback):
        _submission(created_at=NOW.replace(tzinfo=None))
