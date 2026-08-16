import asyncio
from datetime import UTC, datetime
from types import TracebackType
from typing import cast
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.study import application, domain
from src.modules.study.infra import (
    RoomProgressionRepo,
    StudyRoomRepo,
    StudySessionRepo,
)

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


def session_maker() -> async_sessionmaker[AsyncSession]:
    return cast(async_sessionmaker[AsyncSession], FakeSessionMaker())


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
    def __init__(self, room: domain.StudyRoom) -> None:
        self.room = room
        self.session_seen: AsyncSession | None = None
        self.events_present_when_saved = False

    async def get_for_update(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.StudyRoom | None:
        self.session_seen = session
        return self.room if room_id == self.room.room_id else None

    async def save(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        self.session_seen = session
        self.events_present_when_saved = bool(room.events)


def test_room_service_uses_one_session_and_collects_events() -> None:
    room_owner = actor()
    joining_actor = actor()
    room = study_room(room_owner.user_id)
    room.collect_events()
    fake_repo = FakeRoomRepo(room)
    maker = session_maker()
    service = application.RoomService(
        room_repo=cast(StudyRoomRepo, fake_repo),
        progression_repo=cast(RoomProgressionRepo, object()),
        session_maker=maker,
    )

    asyncio.run(
        service.join_open(
            joining_actor, application.JoinRoomCommand(room_id=room.room_id)
        )
    )

    assert fake_repo.session_seen is not None
    assert fake_repo.events_present_when_saved is True
    assert room.events == []
    assert room.active_membership(joining_actor.user_id) is not None


class FakeSessionRepo:
    def __init__(self) -> None:
        self.created: domain.StudySession | None = None
        self.session_seen: AsyncSession | None = None

    async def get_active_for_user(
        self,
        session: AsyncSession,
        user_id: domain.UserId,
        *,
        for_update: bool = False,
    ) -> domain.StudySession | None:
        self.session_seen = session
        return None

    async def add(
        self, session: AsyncSession, study_session: domain.StudySession
    ) -> None:
        self.session_seen = session
        self.created = study_session


def test_session_service_collects_started_event() -> None:
    room_owner = actor()
    room = study_room(room_owner.user_id)
    room.collect_events()
    fake_room_repo = FakeRoomRepo(room)
    fake_session_repo = FakeSessionRepo()
    service = application.SessionService(
        room_repo=cast(StudyRoomRepo, fake_room_repo),
        session_repo=cast(StudySessionRepo, fake_session_repo),
        session_maker=session_maker(),
    )

    asyncio.run(
        service.start(
            room_owner, application.StartSessionCommand(room_id=room.room_id)
        )
    )

    assert fake_session_repo.created is not None
    assert fake_session_repo.created.events == []
    assert fake_room_repo.session_seen is fake_session_repo.session_seen


class FakeContributionRoomRepo:
    def __init__(
        self, room_id: domain.RoomId, user_id: domain.UserId
    ) -> None:
        self.room_id = room_id
        self.user_id = user_id

    async def active_membership_snapshots(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        occurred_at: datetime,
    ) -> list[domain.ActiveMembershipSnapshot]:
        return [domain.ActiveMembershipSnapshot(self.room_id, self.user_id, NOW)]


class FakeContributionSessionRepo:
    async def snapshots_for_user(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        occurred_at: datetime,
    ) -> list[domain.SessionSnapshot]:
        return []


class FakeProgressionRepo:
    def __init__(self, room_id: domain.RoomId) -> None:
        self.progression = domain.RoomProgression(room_id=room_id)
        self.completed_receipt = False

    async def try_add_receipt(self, session: AsyncSession, **values: object) -> bool:
        return True

    async def requirements(
        self, session: AsyncSession
    ) -> list[domain.RoomLevelRequirement]:
        return [
            domain.RoomLevelRequirement(1, 0),
            domain.RoomLevelRequirement(2, 100),
        ]

    async def get_for_update(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.RoomProgression | None:
        return self.progression

    async def save(
        self, session: AsyncSession, progression: domain.RoomProgression
    ) -> None:
        return None

    async def complete_receipt(
        self, session: AsyncSession, **values: object
    ) -> None:
        self.completed_receipt = True


def test_contribution_service_updates_progression_and_collects_events() -> None:
    user = actor().user_id
    room_id = domain.RoomId(uuid4())
    progression_repo = FakeProgressionRepo(room_id)
    service = application.ContributionService(
        room_repo=cast(
            StudyRoomRepo, FakeContributionRoomRepo(room_id=room_id, user_id=user)
        ),
        session_repo=cast(StudySessionRepo, FakeContributionSessionRepo()),
        progression_repo=cast(RoomProgressionRepo, progression_repo),
        session_maker=session_maker(),
    )
    event = application.XPGrantedV1(
        event_id=uuid4(),
        xp_transaction_id=domain.XPTransactionId(uuid4()),
        user_id=user,
        amount=120,
        occurred_at=NOW,
    )

    added = asyncio.run(service.handle_xp_granted(event))

    assert added is True
    assert progression_repo.progression.current_level == 2
    assert progression_repo.progression.total_contribution_xp == 120
    assert progression_repo.progression.events == []
    assert progression_repo.completed_receipt is True
