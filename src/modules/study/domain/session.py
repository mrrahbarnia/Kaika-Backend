from datetime import datetime
from enum import Enum

from src.shared.const import AggregateRoot

from . import errors, events, types


class StudySessionStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"


class StudySession(AggregateRoot):
    def __init__(
        self,
        *,
        session_id: types.SessionId,
        room_id: types.RoomId,
        user_id: types.UserId,
        started_at: datetime,
    ) -> None:

        super().__init__()

        self.session_id = session_id
        self.room_id = room_id
        self.user_id = user_id
        self.started_at = started_at
        self.completed_at: datetime | None = None
        self.status = StudySessionStatus.ACTIVE

        self._record(
            events.StudySessionStarted(
                session_id=session_id,
                room_id=room_id,
                user_id=user_id,
                started_at=started_at,
                occurred_at=started_at,
            )
        )

    def complete(self, *, at: datetime) -> None:

        if self.status is StudySessionStatus.COMPLETED:
            raise errors.SessionAlreadyCompleted()

        if at < self.started_at:
            raise errors.SessionAlreadyCompleted("completion cannot precede start")

        self.status = StudySessionStatus.COMPLETED
        self.completed_at = at
        self._record(
            events.StudySessionCompleted(
                session_id=self.session_id,
                room_id=self.room_id,
                user_id=self.user_id,
                completed_at=at,
                occurred_at=at,
            )
        )


class ActiveSessionPolicy:
    """Cross-aggregate policy; persistence must also enforce uniqueness."""

    @staticmethod
    def ensure_can_start(active_session: StudySession | None) -> None:
        if (active_session is not None) and (
            active_session.status is StudySessionStatus.ACTIVE
        ):
            raise errors.SessionNotAllowed("user already has an active study session")
