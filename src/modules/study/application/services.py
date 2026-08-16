import secrets
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from .. import domain
from ..infra import RoomProgressionRepo, StudyRoomRepo, StudySessionRepo
from .models import (
    ActorContext,
    ChangeRoomMemberCommand,
    CreateRoomCommand,
    CreateRoomResult,
    DecideJoinRequestCommand,
    JoinRoomCommand,
    StartSessionCommand,
    XPGrantedV1,
)


def _now() -> datetime:
    return datetime.now(UTC)


class RoomService:
    def __init__(
        self,
        room_repo: StudyRoomRepo,
        progression_repo: RoomProgressionRepo,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._room_repo = room_repo
        self._progression_repo = progression_repo
        self._session_maker = session_maker

    async def create(
        self, actor: ActorContext, command: CreateRoomCommand
    ) -> CreateRoomResult:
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
            await self._progression_repo.add_empty(session, room_id)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

        return CreateRoomResult(room_id=room_id, invitation_code=invitation_code)

    async def join_open(
        self, actor: ActorContext, command: JoinRoomCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.join_open(
                user_id=actor.user_id,
                invitation_code=command.invitation_code,
                at=_now(),
            )
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

    async def request_join(
        self, actor: ActorContext, command: JoinRoomCommand
    ) -> domain.JoinRequestId:
        request_id = domain.JoinRequestId(uuid7())
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.request_join(
                request_id=request_id,
                user_id=actor.user_id,
                invitation_code=command.invitation_code,
                at=_now(),
            )
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.
        return request_id

    async def accept_join_request(
        self, actor: ActorContext, command: DecideJoinRequestCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.accept_join_request(
                request_id=command.request_id, decided_by=actor.user_id, at=_now()
            )
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

    async def reject_join_request(
        self, actor: ActorContext, command: DecideJoinRequestCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.reject_join_request(
                request_id=command.request_id, decided_by=actor.user_id, at=_now()
            )
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

    async def leave(self, actor: ActorContext, room_id: domain.RoomId) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, room_id)
            room.leave(user_id=actor.user_id, at=_now())
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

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
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

    async def assign_admin(
        self, actor: ActorContext, command: ChangeRoomMemberCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.assign_admin(
                user_id=command.user_id, assigned_by=actor.user_id, at=_now()
            )
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

    async def remove_admin(
        self, actor: ActorContext, command: ChangeRoomMemberCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            room.remove_admin(
                user_id=command.user_id, removed_by=actor.user_id, at=_now()
            )
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

    async def archive(self, actor: ActorContext, room_id: domain.RoomId) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, room_id)
            room.archive(archived_by=actor.user_id, at=_now())
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

    async def soft_delete(
        self, actor: ActorContext, room_id: domain.RoomId
    ) -> None:
        if not actor.is_platform_admin:
            raise domain.StudyAccessDenied("platform administrator required")
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, room_id)
            room.soft_delete(deleted_by=actor.user_id, at=_now())
            await self._room_repo.save(session, room)
            _events = room.collect_events()
            # TODO(outbox): persist `_events` in this transaction.

    async def _required_room_for_update(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.StudyRoom:
        room = await self._room_repo.get_for_update(session, room_id)
        if room is None:
            raise domain.StudyRoomNotFound(str(room_id))
        return room


class SessionService:
    def __init__(
        self,
        room_repo: StudyRoomRepo,
        session_repo: StudySessionRepo,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._room_repo = room_repo
        self._session_repo = session_repo
        self._session_maker = session_maker

    async def start(
        self, actor: ActorContext, command: StartSessionCommand
    ) -> domain.SessionId:
        session_id = domain.SessionId(uuid7())
        started_at = _now()
        try:
            async with self._session_maker.begin() as session:
                room = await self._room_repo.get_for_update(session, command.room_id)
                if room is None:
                    raise domain.StudyRoomNotFound(str(command.room_id))
                room.assert_session_can_start(user_id=actor.user_id, at=started_at)
                active_session = await self._session_repo.get_active_for_user(
                    session, actor.user_id, for_update=True
                )
                domain.ActiveSessionPolicy.ensure_can_start(active_session)
                study_session = domain.StudySession(
                    session_id=session_id,
                    room_id=command.room_id,
                    user_id=actor.user_id,
                    started_at=started_at,
                )
                await self._session_repo.add(session, study_session)
                _events = study_session.collect_events()
                # TODO(outbox): persist `_events` in this transaction.
        except IntegrityError as error:
            raise domain.SessionNotAllowed(
                "user already has an active study session"
            ) from error
        return session_id

    async def complete(
        self, actor: ActorContext, session_id: domain.SessionId
    ) -> None:
        async with self._session_maker.begin() as session:
            study_session = await self._session_repo.get_for_update(session, session_id)
            if study_session is None:
                raise domain.StudySessionNotFound(str(session_id))
            if study_session.user_id != actor.user_id:
                raise domain.StudyAccessDenied("session belongs to another user")
            study_session.complete(at=_now())
            await self._session_repo.save(session, study_session)
            _events = study_session.collect_events()
            # TODO(outbox): persist `_events` in this transaction.


class ContributionService:
    def __init__(
        self,
        room_repo: StudyRoomRepo,
        session_repo: StudySessionRepo,
        progression_repo: RoomProgressionRepo,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._room_repo = room_repo
        self._session_repo = session_repo
        self._progression_repo = progression_repo
        self._session_maker = session_maker

    # TODO(events): register this handler for the Gamification XPGranted v1 event.
    async def handle_xp_granted(self, event: XPGrantedV1) -> bool:
        async with self._session_maker.begin() as session:
            inserted_receipt = await self._progression_repo.try_add_receipt(
                session,
                event_id=event.event_id,
                xp_transaction_id=event.xp_transaction_id,
                user_id=event.user_id,
                processed_at=_now(),
            )
            if not inserted_receipt:
                return False

            memberships = await self._room_repo.active_membership_snapshots(
                session, user_id=event.user_id, occurred_at=event.occurred_at
            )
            sessions = await self._session_repo.snapshots_for_user(
                session, user_id=event.user_id, occurred_at=event.occurred_at
            )
            target = domain.ContributionTargetResolver.resolve(
                user_id=event.user_id,
                memberships=memberships,
                sessions=sessions,
                occurred_at=event.occurred_at,
            )
            if target is None:
                return False

            requirements = await self._progression_repo.requirements(session)
            if not requirements:
                raise domain.MissingLevelRequirement(
                    "room level requirements have not been configured"
                )
            progression = await self._progression_repo.get_for_update(
                session, target.room_id
            )
            if progression is None:
                raise domain.StudyRoomNotFound(str(target.room_id))

            contribution_id = domain.ContributionId(uuid7())
            added = progression.add_contribution(
                contribution_id=contribution_id,
                user_id=event.user_id,
                xp_transaction_id=event.xp_transaction_id,
                amount=event.amount,
                occurred_at=event.occurred_at,
                requirements=requirements,
            )
            await self._progression_repo.save(session, progression)
            await self._progression_repo.complete_receipt(
                session,
                event_id=event.event_id,
                room_id=target.room_id,
                contribution_id=contribution_id,
            )
            _events = progression.collect_events()
            # TODO(outbox): persist `_events` in this transaction.
            return added
