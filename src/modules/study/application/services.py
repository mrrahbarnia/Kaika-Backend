import secrets
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.modules.taxonomy.application import CategoryLookup
from src.shared.const import DBLock

from .. import domain
from ..infra import StudyRoomRepo, StudySessionRepo
from . import errors
from .models import (
    ActorContext,
    AdmissionResult,
    AdmissionStatus,
    ChangeRoomMemberCommand,
    CreateRoomCommand,
    CreateRoomResult,
    DecideJoinRequestCommand,
    JoinRoomCommand,
    StartSessionCommand,
)


def _now() -> datetime:
    return datetime.now(UTC)


class RoomService:
    def __init__(
        self,
        room_repo: StudyRoomRepo,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        category_lookup: CategoryLookup,
    ) -> None:
        self._room_repo = room_repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._category_lookup = category_lookup

    async def create(
        self, actor: ActorContext, command: CreateRoomCommand
    ) -> CreateRoomResult:
        requested_category_ids = frozenset(command.category_ids)
        active_category_ids = await self._category_lookup.active_category_ids(
            requested_category_ids
        )
        missing_category_ids = requested_category_ids - active_category_ids
        if missing_category_ids:
            raise errors.UnknownOrInactiveCategories(frozenset(missing_category_ids))
        created_at = _now()
        room_id = domain.RoomId(uuid7())
        invitation_code = secrets.token_urlsafe(18)
        room = domain.StudyRoom(
            room_id=room_id,
            owner_id=actor.user_id,
            name=command.name,
            description=command.description,
            visibility=command.visibility,
            join_policy=command.join_policy,
            capacity=command.capacity,
            invitation_code=invitation_code,
            category_ids=command.category_ids,
            created_at=created_at,
            closes_at=command.closes_at,
        )
        async with self._session_maker.begin() as session:
            await self._room_repo.add(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

        return CreateRoomResult(room_id=room_id, invitation_code=invitation_code)

    async def admit(
        self, actor: ActorContext, command: JoinRoomCommand
    ) -> AdmissionResult:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            request_id: domain.JoinRequestId | None = None
            if room.join_policy is domain.RoomJoinPolicy.OPEN:
                room.join_open(
                    user_id=actor.user_id,
                    invitation_code=command.invitation_code,
                    at=_now(),
                )
                result = AdmissionResult(status=AdmissionStatus.JOINED)
            else:
                request_id = domain.JoinRequestId(uuid7())
                room.request_join(
                    request_id=request_id,
                    user_id=actor.user_id,
                    invitation_code=command.invitation_code,
                    at=_now(),
                )
                result = AdmissionResult(
                    status=AdmissionStatus.PENDING, request_id=request_id
                )
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

        return result

    async def accept_join_request(
        self, actor: ActorContext, command: DecideJoinRequestCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.accept_join_request(
                request_id=command.request_id, decided_by=actor.user_id, at=_now()
            )
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def reject_join_request(
        self, actor: ActorContext, command: DecideJoinRequestCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.reject_join_request(
                request_id=command.request_id, decided_by=actor.user_id, at=_now()
            )
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def leave(self, actor: ActorContext, room_id: domain.RoomId) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, room_id)
            room.leave(user_id=actor.user_id, at=_now())
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def transfer_ownership(
        self, actor: ActorContext, command: ChangeRoomMemberCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.transfer_ownership(
                current_owner_id=actor.user_id,
                new_owner_id=command.user_id,
                at=_now(),
            )
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def assign_admin(
        self, actor: ActorContext, command: ChangeRoomMemberCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.assign_admin(
                user_id=command.user_id, assigned_by=actor.user_id, at=_now()
            )
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def remove_admin(
        self, actor: ActorContext, command: ChangeRoomMemberCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.remove_admin(
                user_id=command.user_id, removed_by=actor.user_id, at=_now()
            )
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def archive(self, actor: ActorContext, room_id: domain.RoomId) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, room_id)
            room.archive(archived_by=actor.user_id, at=_now())
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def soft_delete(self, actor: ActorContext, room_id: domain.RoomId) -> None:
        if not actor.is_platform_admin:
            raise errors.StudyAccessDenied("platform administrator required")
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, room_id)
            room.soft_delete(deleted_by=actor.user_id, at=_now())
            await self._room_repo.save(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def _required_room_for_update(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.StudyRoom:
        room = await self._room_repo.get_for_update(
            session, room_id, db_lock=DBLock(is_active=True)
        )
        if room is None:
            raise errors.StudyRoomNotFound(str(room_id))
        return room


class SessionService:
    def __init__(
        self,
        room_repo: StudyRoomRepo,
        session_repo: StudySessionRepo,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
    ) -> None:
        self._room_repo = room_repo
        self._session_repo = session_repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer

    async def start(
        self, actor: ActorContext, command: StartSessionCommand
    ) -> domain.SessionId:
        session_id = domain.SessionId(uuid7())
        started_at = _now()
        try:
            async with self._session_maker.begin() as session:
                room = await self._room_repo.get_for_update(
                    session,
                    command.room_id,
                    db_lock=DBLock(is_active=True),
                )
                if room is None:
                    raise errors.StudyRoomNotFound(str(command.room_id))
                room.assert_session_can_start(user_id=actor.user_id, at=started_at)
                active_session = await self._session_repo.get_active_for_user(
                    session, actor.user_id
                )
                domain.ActiveSessionPolicy.ensure_can_start(active_session)
                study_session = domain.StudySession(
                    session_id=session_id,
                    room_id=command.room_id,
                    user_id=actor.user_id,
                    started_at=started_at,
                )
                await self._session_repo.add(session, study_session)
                await self._outbox_writer.write(
                    session=session,
                    events=study_session.collect_events(),
                    schema_version=1,
                )
        except IntegrityError as error:
            raise domain.SessionNotAllowed(
                "user already has an active study session"
            ) from error
        return session_id

    async def complete(self, actor: ActorContext, session_id: domain.SessionId) -> None:
        async with self._session_maker.begin() as session:
            study_session = await self._session_repo.get_for_update(
                session, session_id, db_lock=DBLock(is_active=True)
            )
            if study_session is None:
                raise errors.StudySessionNotFound(str(session_id))
            if study_session.user_id != actor.user_id:
                raise errors.StudyAccessDenied("session belongs to another user")
            study_session.complete(at=_now())
            await self._session_repo.save(session, study_session)
            await self._outbox_writer.write(
                session=session,
                events=study_session.collect_events(),
                schema_version=1,
            )
