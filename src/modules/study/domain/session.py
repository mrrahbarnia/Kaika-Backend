from datetime import datetime
from enum import StrEnum, auto

from src.shared.const import AggregateRoot

from . import errors, events, types


class StudySessionStatus(StrEnum):
    ACTIVE = auto()
    COMPLETED = auto()


class StudySession(AggregateRoot):
    def __init__(
        self,
        *,
        session_id: types.SessionId,
        room_id: types.RoomId,
        user_id: types.UserId,
        started_at: datetime,
        catalog_id: types.CatalogId | None = None,
        plan_block_id: types.PlanBlockId | None = None,
    ) -> None:
        super().__init__()

        self._validate_timestamp(started_at)

        self.session_id = session_id
        self.room_id = room_id
        self.user_id = user_id
        self.catalog_id = catalog_id
        self.plan_block_id = plan_block_id
        self.started_at = started_at
        self.completed_at: datetime | None = None
        self.status = StudySessionStatus.ACTIVE

        self._record(
            events.StudySessionStarted(
                session_id=session_id,
                room_id=room_id,
                user_id=user_id,
                started_at=started_at,
                catalog_id=catalog_id,
                plan_block_id=plan_block_id,
                occurred_at=started_at,
            )
        )

    @classmethod
    def rehydrate(
        cls,
        *,
        session_id: types.SessionId,
        room_id: types.RoomId,
        user_id: types.UserId,
        started_at: datetime,
        status: StudySessionStatus,
        completed_at: datetime | None,
        catalog_id: types.CatalogId | None = None,
        plan_block_id: types.PlanBlockId | None = None,
    ) -> "StudySession":
        cls._validate_timestamp(started_at)

        if completed_at is not None:
            cls._validate_timestamp(completed_at)

        if (status is StudySessionStatus.ACTIVE) and (completed_at is not None):
            raise ValueError("active session cannot have a completion time")

        if (status is StudySessionStatus.COMPLETED) and (completed_at is None):
            raise ValueError("completed session requires a completion time")

        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.session_id = session_id
        instance.room_id = room_id
        instance.user_id = user_id
        instance.catalog_id = catalog_id
        instance.plan_block_id = plan_block_id
        instance.started_at = started_at
        instance.completed_at = completed_at
        instance.status = status
        return instance

    def complete(self, *, at: datetime) -> None:
        self._validate_timestamp(at)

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
                started_at=self.started_at,
                catalog_id=self.catalog_id,
                plan_block_id=self.plan_block_id,
                occurred_at=at,
            )
        )

    @staticmethod
    def _validate_timestamp(value: datetime) -> None:
        offset = value.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError("study timestamps must be timezone-aware UTC")


class ActiveSessionPolicy:
    """Cross-aggregate policy; persistence must also enforce uniqueness."""

    @staticmethod
    def ensure_can_start(active_session: StudySession | None) -> None:
        if (active_session is not None) and (
            active_session.status is StudySessionStatus.ACTIVE
        ):
            raise errors.SessionNotAllowed("user already has an active study session")
