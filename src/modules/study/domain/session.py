from datetime import datetime, timedelta
from enum import StrEnum, auto

from src.shared.const import AggregateRoot

from . import errors, events, types


class StudySessionStatus(StrEnum):
    ACTIVE = auto()
    COMPLETED = auto()
    STALE = auto()


class StudySessionMode(StrEnum):
    TIMER = auto()
    OPEN_ENDED = auto()


class StudySession(AggregateRoot):
    def __init__(
        self,
        *,
        session_id: types.SessionId,
        room_id: types.RoomId,
        user_id: types.UserId,
        started_at: datetime,
        mode: StudySessionMode,
        catalog_id: types.CatalogId | None = None,
        plan_block_id: types.PlanBlockId | None = None,
        planned_duration_minutes: int | None = None,
    ) -> None:
        super().__init__()

        self._validate_timestamp(started_at)
        self._validate_timing(mode, planned_duration_minutes)
        self._validate_source(catalog_id, plan_block_id)

        self.session_id = session_id
        self.room_id = room_id
        self.user_id = user_id
        self.catalog_id = catalog_id
        self.plan_block_id = plan_block_id
        self.started_at = started_at
        self.mode = mode
        self.planned_duration_minutes = planned_duration_minutes
        self.completed_at: datetime | None = None
        self.staled_at: datetime | None = None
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
        mode: StudySessionMode,
        planned_duration_minutes: int | None,
        status: StudySessionStatus,
        completed_at: datetime | None,
        staled_at: datetime | None,
        catalog_id: types.CatalogId | None = None,
        plan_block_id: types.PlanBlockId | None = None,
    ) -> "StudySession":
        cls._validate_timestamp(started_at)
        cls._validate_timing(mode, planned_duration_minutes)
        cls._validate_source(catalog_id, plan_block_id)

        if completed_at is not None:
            cls._validate_timestamp(completed_at)
        if staled_at is not None:
            cls._validate_timestamp(staled_at)

        if status is StudySessionStatus.ACTIVE and (
            completed_at is not None or staled_at is not None
        ):
            raise ValueError("active session cannot have a terminal time")
        if status is StudySessionStatus.COMPLETED and (
            completed_at is None or staled_at is not None
        ):
            raise ValueError("completed session requires only a completion time")
        if status is StudySessionStatus.STALE and (
            completed_at is not None or staled_at is None
        ):
            raise ValueError("stale session requires only a stale time")

        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.session_id = session_id
        instance.room_id = room_id
        instance.user_id = user_id
        instance.catalog_id = catalog_id
        instance.plan_block_id = plan_block_id
        instance.started_at = started_at
        instance.mode = mode
        instance.planned_duration_minutes = planned_duration_minutes
        instance.completed_at = completed_at
        instance.staled_at = staled_at
        instance.status = status
        return instance

    def complete(self, *, at: datetime) -> None:
        self._validate_timestamp(at)

        if self.status is StudySessionStatus.COMPLETED:
            return
        if self.status is StudySessionStatus.STALE:
            raise errors.SessionNotAllowed("stale study session cannot be completed")

        if at < self.started_at:
            raise errors.SessionAlreadyCompleted("completion cannot precede start")

        completed_at = at
        if self.mode is StudySessionMode.TIMER:
            if self.planned_duration_minutes is None:
                raise RuntimeError("timer session requires a planned duration")

            planned_end = self.started_at + timedelta(
                minutes=self.planned_duration_minutes
            )
            completed_at = min(at, planned_end)

        self.status = StudySessionStatus.COMPLETED
        self.completed_at = completed_at
        self._record(
            events.StudySessionCompleted(
                session_id=self.session_id,
                room_id=self.room_id,
                user_id=self.user_id,
                completed_at=completed_at,
                started_at=self.started_at,
                catalog_id=self.catalog_id,
                plan_block_id=self.plan_block_id,
                occurred_at=at,
            )
        )

    def stale_at(
        self, *, max_open_session_minutes: int, timer_grace_minutes: int
    ) -> datetime:
        if self.mode is StudySessionMode.TIMER:
            if self.planned_duration_minutes is None:
                raise RuntimeError("timer session requires a planned duration")
            return self.started_at + timedelta(
                minutes=self.planned_duration_minutes + timer_grace_minutes
            )
        return self.started_at + timedelta(minutes=max_open_session_minutes)

    def is_overdue(
        self,
        *,
        at: datetime,
        max_open_session_minutes: int,
        timer_grace_minutes: int,
    ) -> bool:
        self._validate_timestamp(at)
        return at >= self.stale_at(
            max_open_session_minutes=max_open_session_minutes,
            timer_grace_minutes=timer_grace_minutes,
        )

    def mark_stale(
        self,
        *,
        at: datetime,
        max_open_session_minutes: int,
        timer_grace_minutes: int,
    ) -> None:
        self._validate_timestamp(at)
        if self.status is StudySessionStatus.STALE:
            return

        if self.status is StudySessionStatus.COMPLETED:
            raise errors.SessionNotAllowed(
                "completed study session cannot become stale"
            )

        if not self.is_overdue(
            at=at,
            max_open_session_minutes=max_open_session_minutes,
            timer_grace_minutes=timer_grace_minutes,
        ):
            raise errors.SessionNotAllowed(
                "study session has not reached its stale time"
            )

        self.status = StudySessionStatus.STALE
        self.staled_at = at

    @staticmethod
    def _validate_timestamp(value: datetime) -> None:
        offset = value.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError("study timestamps must be timezone-aware UTC")

    @staticmethod
    def _validate_source(
        catalog_id: types.CatalogId | None, plan_block_id: types.PlanBlockId | None
    ) -> None:
        if (catalog_id is None and plan_block_id is None) or (
            catalog_id is not None and plan_block_id is not None
        ):
            raise ValueError("exactly one of catalog_id or plan_block_id is required")

    @staticmethod
    def _validate_timing(
        mode: StudySessionMode, planned_duration_minutes: int | None
    ) -> None:
        if mode is StudySessionMode.TIMER:
            if planned_duration_minutes is None or planned_duration_minutes < 1:
                raise ValueError("timer session requires a positive planned duration")
        elif planned_duration_minutes is not None:
            raise ValueError("open-ended session cannot have a planned duration")


class ActiveSessionPolicy:
    """Cross-aggregate policy; persistence must also enforce uniqueness."""

    @staticmethod
    def ensure_can_start(active_session: StudySession | None) -> None:
        if (active_session is not None) and (
            active_session.status is StudySessionStatus.ACTIVE
        ):
            raise errors.SessionNotAllowed("user already has an active study session")
