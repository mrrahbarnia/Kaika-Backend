import asyncio
from collections.abc import Iterable
from datetime import UTC, datetime
from types import TracebackType
from typing import cast
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.events import OutboxWriter
from src.modules.study import application, domain
from src.modules.study.infra import StudyRoomRepo, StudySessionRepo
from src.shared.const import DBLock, DomainEvent

NOW = datetime.now(UTC)


class FakeTransaction:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def __aenter__(self) -> AsyncSession:
        return self.session

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        return False


class FakeSessionMaker:
    def __init__(self) -> None:
        self.session = cast(AsyncSession, object())

    def begin(self) -> FakeTransaction:
        return FakeTransaction(self.session)


class FakeOutboxWriter:
    def __init__(self) -> None:
        self.session_seen: AsyncSession | None = None
        self.events: list[DomainEvent] = []

    async def write(
        self,
        *,
        session: AsyncSession,
        events: Iterable[DomainEvent],
        schema_version: int,
    ) -> None:
        assert schema_version == 1
        self.session_seen = session
        self.events.extend(events)


def actor() -> application.ActorContext:
    return application.ActorContext(
        user_id=domain.UserId(uuid4()),
        platform_role=application.PlatformRole.USER,
    )


def study_room(owner_id: domain.UserId) -> domain.StudyRoom:
    return domain.StudyRoom(
        room_id=domain.RoomId(uuid4()),
        owner_id=owner_id,
        name="Room",
        visibility=domain.RoomVisibility.VISIBLE,
        join_policy=domain.RoomJoinPolicy.OPEN,
        capacity=3,
        invitation_code="code",
        created_at=NOW,
    )


class FakeRoomRepo:
    def __init__(self, room: domain.StudyRoom | None = None) -> None:
        self.room = room
        self.session_seen: AsyncSession | None = None
        self.events_present_when_saved = False

    async def add(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        self.session_seen = session
        self.room = room

    async def get_for_update(
        self,
        session: AsyncSession,
        room_id: domain.RoomId,
        *,
        db_lock: DBLock,
    ) -> domain.StudyRoom | None:
        assert db_lock.is_active
        self.session_seen = session
        if self.room is None or room_id != self.room.room_id:
            return None
        return self.room

    async def save(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        self.session_seen = session
        self.events_present_when_saved = bool(room.events)


class FakeSessionRepo:
    def __init__(self, study_session: domain.StudySession | None = None) -> None:
        self.study_session = study_session
        self.session_seen: AsyncSession | None = None
        self.events_present_when_saved = False

    async def get_active_for_user(
        self,
        session: AsyncSession,
        user_id: domain.UserId,
    ) -> domain.StudySession | None:
        self.session_seen = session
        if (
            self.study_session is not None
            and self.study_session.user_id == user_id
            and self.study_session.status is domain.StudySessionStatus.ACTIVE
        ):
            return self.study_session
        return None

    async def add(
        self, session: AsyncSession, study_session: domain.StudySession
    ) -> None:
        self.session_seen = session
        self.study_session = study_session

    async def get_for_update(
        self,
        session: AsyncSession,
        session_id: domain.SessionId,
        *,
        db_lock: DBLock,
    ) -> domain.StudySession | None:
        assert db_lock.is_active
        self.session_seen = session
        if self.study_session is None or self.study_session.session_id != session_id:
            return None
        return self.study_session

    async def save(
        self, session: AsyncSession, study_session: domain.StudySession
    ) -> None:
        self.session_seen = session
        self.events_present_when_saved = bool(study_session.events)


def test_room_creation_persists_no_progression_and_writes_events() -> None:
    room_repo = FakeRoomRepo()
    outbox = FakeOutboxWriter()
    maker = FakeSessionMaker()
    service = application.RoomService(
        room_repo=cast(StudyRoomRepo, room_repo),
        session_maker=cast(async_sessionmaker[AsyncSession], maker),
        outbox_writer=cast(OutboxWriter, outbox),
    )

    asyncio.run(
        service.create(
            actor(),
            application.CreateRoomCommand(
                name="Room",
                visibility=domain.RoomVisibility.VISIBLE,
                join_policy=domain.RoomJoinPolicy.OPEN,
                capacity=3,
            ),
        )
    )

    assert room_repo.room is not None
    assert room_repo.room.events == []
    assert room_repo.session_seen is maker.session
    assert outbox.session_seen is maker.session
    assert [type(event).__name__ for event in outbox.events] == [
        "StudyRoomCreated",
        "RoomInvitationCodeCreated",
    ]


def test_room_service_uses_one_session_and_writes_events_after_save() -> None:
    room_owner = actor()
    joining_actor = actor()
    room = study_room(room_owner.user_id)
    room.collect_events()
    room_repo = FakeRoomRepo(room)
    outbox = FakeOutboxWriter()
    maker = FakeSessionMaker()
    service = application.RoomService(
        room_repo=cast(StudyRoomRepo, room_repo),
        session_maker=cast(async_sessionmaker[AsyncSession], maker),
        outbox_writer=cast(OutboxWriter, outbox),
    )

    asyncio.run(
        service.join_open(
            joining_actor, application.JoinRoomCommand(room_id=room.room_id)
        )
    )

    assert room_repo.events_present_when_saved is True
    assert room.events == []
    assert room.active_membership(joining_actor.user_id) is not None
    assert room_repo.session_seen is maker.session
    assert outbox.session_seen is maker.session
    assert isinstance(outbox.events[0], domain.UserJoinedStudyRoom)


def test_session_start_and_completion_write_events_in_their_transactions() -> None:
    room_owner = actor()
    room = study_room(room_owner.user_id)
    room.collect_events()
    room_repo = FakeRoomRepo(room)
    session_repo = FakeSessionRepo()
    outbox = FakeOutboxWriter()
    maker = FakeSessionMaker()
    service = application.SessionService(
        room_repo=cast(StudyRoomRepo, room_repo),
        session_repo=cast(StudySessionRepo, session_repo),
        session_maker=cast(async_sessionmaker[AsyncSession], maker),
        outbox_writer=cast(OutboxWriter, outbox),
    )

    session_id = asyncio.run(
        service.start(
            room_owner, application.StartSessionCommand(room_id=room.room_id)
        )
    )

    assert session_repo.study_session is not None
    assert session_repo.study_session.events == []
    assert isinstance(outbox.events[0], domain.StudySessionStarted)
    assert session_repo.session_seen is maker.session
    assert outbox.session_seen is maker.session

    asyncio.run(service.complete(room_owner, session_id))

    assert session_repo.events_present_when_saved is True
    assert session_repo.study_session.events == []
    assert isinstance(outbox.events[1], domain.StudySessionCompleted)
    assert session_repo.session_seen is maker.session
    assert outbox.session_seen is maker.session
