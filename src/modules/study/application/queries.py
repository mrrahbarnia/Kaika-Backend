import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime
from typing import TypedDict, cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import StudyReadRepo, StudyRoomRepo, StudySessionRepo
from ..infra.db_models import StudySessionModel
from . import errors
from .models import (
    ActiveRoomSessionSummary,
    ActorContext,
    CursorPage,
    JoinRequestView,
    LongestActiveSessionView,
    MemberCountRoomSummary,
    MembershipView,
    NewestRoomSummary,
    OnlineMemberCountRoomSummary,
    RoomCallerStatus,
    RoomDetail,
    RoomDetailView,
    RoomPage,
    RoomSort,
    SessionView,
)


class _RoomCursorPayload(TypedDict):
    version: int
    sort: str
    created_at: str
    room_id: str
    count: int | None


@dataclass(frozen=True)
class _RoomPageCursor:
    sort: RoomSort
    created_at: datetime
    room_id: domain.RoomId
    count: int | None


def _encode_cursor(timestamp: datetime, identifier: UUID) -> str:
    raw = f"{timestamp.isoformat()}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(value: str | None) -> tuple[datetime, UUID] | None:
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        timestamp_text, identifier_text = raw.split("|", maxsplit=1)
        timestamp = datetime.fromisoformat(timestamp_text)
        identifier = UUID(identifier_text)

    except (binascii.Error, ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid Study cursor") from error

    offset = timestamp.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("invalid Study cursor timestamp")

    return timestamp, identifier


def _encode_room_cursor(
    *,
    sort: RoomSort,
    created_at: datetime,
    room_id: domain.RoomId,
    count: int | None = None,
) -> str:
    payload: _RoomCursorPayload = {
        "version": 1,
        "sort": sort.value,
        "created_at": created_at.isoformat(),
        "room_id": str(room_id),
        "count": count,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_room_cursor(value: str | None, sort: RoomSort) -> _RoomPageCursor | None:
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        payload = cast(_RoomCursorPayload, json.loads(raw))
        if set(payload) != {"version", "sort", "created_at", "room_id", "count"}:
            raise ValueError
        if payload["version"] != 1 or payload["sort"] != sort.value:
            raise ValueError
        created_at = datetime.fromisoformat(payload["created_at"])
        room_id = domain.RoomId(UUID(payload["room_id"]))
        count = payload["count"]
        if sort is RoomSort.NEWEST:
            if count is not None:
                raise ValueError
        elif not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise ValueError
    except (
        binascii.Error,
        json.JSONDecodeError,
        KeyError,
        TypeError,
        UnicodeDecodeError,
        ValueError,
    ) as error:
        raise ValueError("invalid Study room cursor") from error

    offset = created_at.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("invalid Study room cursor timestamp")
    return _RoomPageCursor(
        sort=sort,
        created_at=created_at,
        room_id=room_id,
        count=count,
    )


def _validate_limit(limit: int) -> None:
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")


class StudyQueryService:
    def __init__(
        self,
        room_repo: StudyRoomRepo,
        session_repo: StudySessionRepo,
        read_repo: StudyReadRepo,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._room_repo = room_repo
        self._session_repo = session_repo
        self._read_repo = read_repo
        self._session_maker = session_maker

    async def discover_rooms(
        self,
        actor: ActorContext | None = None,
        *,
        text: str | None = None,
        join_policy: domain.RoomJoinPolicy | None = None,
        sort: RoomSort = RoomSort.NEWEST,
        cursor: str | None = None,
        limit: int = 20,
    ) -> RoomPage:
        _validate_limit(limit)
        decoded_cursor = _decode_room_cursor(cursor, sort)
        normalized_text = text.strip() if text is not None else ""
        async with self._session_maker.begin() as session:
            exact_room_id = (
                await self._read_repo.invitation_room_id(
                    session,
                    invitation_code=normalized_text,
                )
                if normalized_text
                else None
            )
            if exact_room_id is not None and decoded_cursor is not None:
                raise ValueError("invitation-code results do not accept a cursor")
            total_count = await self._read_repo.room_count(
                session,
                text="" if exact_room_id is not None else normalized_text,
                join_policy=join_policy,
                user_id=None,
                exact_room_id=exact_room_id,
            )
            return await self._room_page(
                session,
                text="" if exact_room_id is not None else normalized_text,
                join_policy=join_policy,
                user_id=None,
                exact_room_id=exact_room_id,
                caller_user_id=actor.user_id if actor is not None else None,
                sort=sort,
                cursor=decoded_cursor,
                limit=limit,
                total_count=total_count,
            )

    async def list_my_rooms(
        self,
        actor: ActorContext,
        *,
        text: str | None = None,
        sort: RoomSort = RoomSort.NEWEST,
        cursor: str | None = None,
        limit: int = 20,
    ) -> RoomPage:
        _validate_limit(limit)
        decoded_cursor = _decode_room_cursor(cursor, sort)
        async with self._session_maker.begin() as session:
            normalized_text = text.strip() if text is not None else ""
            total_count = await self._read_repo.room_count(
                session,
                text=normalized_text,
                join_policy=None,
                user_id=actor.user_id,
                exact_room_id=None,
            )
            return await self._room_page(
                session,
                text=normalized_text,
                join_policy=None,
                user_id=actor.user_id,
                exact_room_id=None,
                caller_user_id=None,
                sort=sort,
                cursor=decoded_cursor,
                limit=limit,
                total_count=total_count,
            )

    async def _room_page(
        self,
        session: AsyncSession,
        *,
        text: str,
        join_policy: domain.RoomJoinPolicy | None,
        user_id: domain.UserId | None,
        exact_room_id: domain.RoomId | None,
        caller_user_id: domain.UserId | None,
        sort: RoomSort,
        cursor: _RoomPageCursor | None,
        limit: int,
        total_count: int,
    ) -> RoomPage:
        if sort is RoomSort.NEWEST:
            newest_cursor = (
                (cursor.created_at, cursor.room_id) if cursor is not None else None
            )
            rows = await self._read_repo.newest_rooms(
                session,
                text=text,
                join_policy=join_policy,
                user_id=user_id,
                exact_room_id=exact_room_id,
                cursor=newest_cursor,
                limit=limit,
            )
            page_rows = rows[:limit]
            caller_statuses = await self._caller_statuses(
                session,
                tuple((row.id, row.join_policy) for row in page_rows),
                caller_user_id,
            )
            next_cursor = (
                _encode_room_cursor(
                    sort=sort,
                    created_at=page_rows[-1].created_at,
                    room_id=page_rows[-1].id,
                )
                if len(rows) > limit and exact_room_id is None
                else None
            )
            return RoomPage(
                items=tuple(
                    NewestRoomSummary(
                        room_id=row.id,
                        name=row.name,
                        image=row.image,
                        visibility=row.visibility,
                        join_policy=row.join_policy,
                        caller_status=caller_statuses[row.id],
                    )
                    for row in page_rows
                ),
                next_cursor=next_cursor,
                total_count=total_count,
            )

        count_cursor = (
            (cursor.count, cursor.created_at, cursor.room_id)
            if cursor is not None and cursor.count is not None
            else None
        )
        if sort is RoomSort.MEMBERS:
            member_rows = await self._read_repo.rooms_by_member_count(
                session,
                text=text,
                join_policy=join_policy,
                user_id=user_id,
                exact_room_id=exact_room_id,
                cursor=count_cursor,
                limit=limit,
            )
            page_member_rows = member_rows[:limit]
            caller_statuses = await self._caller_statuses(
                session,
                tuple((row.id, row.join_policy) for row in page_member_rows),
                caller_user_id,
            )
            member_next_cursor = (
                _encode_room_cursor(
                    sort=sort,
                    created_at=page_member_rows[-1].created_at,
                    room_id=page_member_rows[-1].id,
                    count=page_member_rows[-1].member_count,
                )
                if len(member_rows) > limit and exact_room_id is None
                else None
            )
            return RoomPage(
                items=tuple(
                    MemberCountRoomSummary(
                        room_id=row.id,
                        name=row.name,
                        image=row.image,
                        visibility=row.visibility,
                        join_policy=row.join_policy,
                        caller_status=caller_statuses[row.id],
                        capacity=row.capacity,
                        member_count=row.member_count,
                    )
                    for row in page_member_rows
                ),
                next_cursor=member_next_cursor,
                total_count=total_count,
            )

        online_rows = await self._read_repo.rooms_by_online_member_count(
            session,
            text=text,
            join_policy=join_policy,
            user_id=user_id,
            exact_room_id=exact_room_id,
            cursor=count_cursor,
            limit=limit,
        )
        page_online_rows = online_rows[:limit]
        caller_statuses = await self._caller_statuses(
            session,
            tuple((row.id, row.join_policy) for row in page_online_rows),
            caller_user_id,
        )
        online_next_cursor = (
            _encode_room_cursor(
                sort=sort,
                created_at=page_online_rows[-1].created_at,
                room_id=page_online_rows[-1].id,
                count=page_online_rows[-1].online_member_count,
            )
            if len(online_rows) > limit and exact_room_id is None
            else None
        )
        return RoomPage(
            items=tuple(
                OnlineMemberCountRoomSummary(
                    room_id=row.id,
                    name=row.name,
                    image=row.image,
                    visibility=row.visibility,
                    join_policy=row.join_policy,
                    caller_status=caller_statuses[row.id],
                    online_member_count=row.online_member_count,
                )
                for row in page_online_rows
            ),
            next_cursor=online_next_cursor,
            total_count=total_count,
        )

    async def _caller_statuses(
        self,
        session: AsyncSession,
        rooms: tuple[tuple[domain.RoomId, domain.RoomJoinPolicy], ...],
        user_id: domain.UserId | None,
    ) -> dict[domain.RoomId, RoomCallerStatus | None]:
        statuses: dict[domain.RoomId, RoomCallerStatus | None] = {
            room_id: None for room_id, _ in rooms
        }
        if user_id is None or not rooms:
            return statuses

        states = await self._read_repo.caller_room_states(
            session,
            room_ids=tuple(room_id for room_id, _ in rooms),
            user_id=user_id,
        )
        state_by_room: dict[domain.RoomId, tuple[bool, bool]] = {
            state.room_id: (state.is_member, state.has_pending_request)
            for state in states
        }
        for room_id, join_policy in rooms:
            is_member, has_pending_request = state_by_room[room_id]
            if is_member:
                statuses[room_id] = RoomCallerStatus.MEMBER
            elif (
                join_policy is domain.RoomJoinPolicy.APPROVAL_REQUIRED
                and has_pending_request
            ):
                statuses[room_id] = RoomCallerStatus.PENDING
            else:
                statuses[room_id] = RoomCallerStatus.NOT_MEMBER
        return statuses

    async def get_room(
        self, room_id: domain.RoomId, actor: ActorContext | None = None
    ) -> RoomDetail:
        async with self._session_maker.begin() as session:
            room = await self._required_room(session, room_id)
            self._assert_can_view_room(room, actor)
            reveal_invitation = actor is not None and (
                actor.is_platform_admin or self._is_room_moderator(room, actor.user_id)
            )
            return RoomDetail(
                room_id=room.room_id,
                owner_id=room.owner_id,
                name=room.name,
                image=room.image,
                description=room.description,
                visibility=room.visibility,
                join_policy=room.join_policy,
                capacity=room.capacity,
                status=room.status,
                invitation_code=room.invitation_code if reveal_invitation else None,
                created_at=room.created_at,
            )

    async def get_room_view(
        self, room_id: domain.RoomId, actor: ActorContext | None = None
    ) -> RoomDetailView:
        async with self._session_maker.begin() as session:
            projection = await self._read_repo.room_detail(
                session,
                room_id=room_id,
                user_id=actor.user_id if actor is not None else None,
            )
        if projection is None:
            raise errors.StudyRoomNotFound(str(room_id))

        if not ((actor is not None) and (actor.is_platform_admin)):
            is_public = (
                projection.status is domain.RoomStatus.ACTIVE
                and projection.visibility is domain.RoomVisibility.VISIBLE
            )
            if not is_public and projection.role is None:
                raise errors.StudyAccessDenied("room is not publicly visible")

        return RoomDetailView(
            room_id=projection.room_id,
            name=projection.name,
            image=projection.image,
            description=projection.description,
            join_policy=projection.join_policy,
            capacity=projection.capacity,
            member_count=projection.member_count,
            invitation_code=(
                projection.invitation_code if projection.role is not None else None
            ),
            role=projection.role,
            has_pending_join_request=projection.has_pending_join_request,
            pending_join_request_count=projection.pending_join_request_count,
        )

    async def list_memberships(
        self,
        actor: ActorContext,
        room_id: domain.RoomId,
        *,
        cursor: str | None = None,
        limit: int = 20,
    ) -> CursorPage[MembershipView]:
        _validate_limit(limit)
        decoded_cursor = _decode_cursor(cursor)
        typed_cursor = (
            (decoded_cursor[0], domain.UserId(decoded_cursor[1]))
            if decoded_cursor is not None
            else None
        )
        async with self._session_maker.begin() as session:
            room = await self._required_room(session, room_id)
            self._assert_active_member_or_platform_admin(room, actor)
            rows = await self._read_repo.memberships(
                session,
                room_id=room_id,
                cursor=typed_cursor,
                limit=limit,
            )
        page_rows = rows[:limit]
        next_cursor = (
            _encode_cursor(page_rows[-1].joined_at, page_rows[-1].user_id)
            if len(rows) > limit
            else None
        )
        return CursorPage(
            items=tuple(
                MembershipView(
                    user_id=domain.UserId(row.user_id),
                    role=domain.MembershipRole(row.role),
                    joined_at=row.joined_at,
                )
                for row in page_rows
            ),
            next_cursor=next_cursor,
        )

    async def list_pending_requests(
        self,
        actor: ActorContext,
        room_id: domain.RoomId,
        *,
        cursor: str | None = None,
        limit: int = 20,
    ) -> CursorPage[JoinRequestView]:
        _validate_limit(limit)
        decoded_cursor = _decode_cursor(cursor)
        typed_cursor = (
            (decoded_cursor[0], domain.JoinRequestId(decoded_cursor[1]))
            if decoded_cursor is not None
            else None
        )
        async with self._session_maker.begin() as session:
            room = await self._required_room(session, room_id)
            if not actor.is_platform_admin and not self._is_room_moderator(
                room, actor.user_id
            ):
                raise errors.StudyAccessDenied("room moderator required")
            rows = await self._read_repo.pending_requests(
                session,
                room_id=room_id,
                cursor=typed_cursor,
                limit=limit,
            )
        page_rows = rows[:limit]
        next_cursor = (
            _encode_cursor(page_rows[-1].requested_at, page_rows[-1].id)
            if len(rows) > limit
            else None
        )
        return CursorPage(
            items=tuple(
                JoinRequestView(
                    request_id=domain.JoinRequestId(row.id),
                    user_id=domain.UserId(row.user_id),
                    requested_at=row.requested_at,
                )
                for row in page_rows
            ),
            next_cursor=next_cursor,
        )

    async def get_active_room_session_summary(
        self, room_id: domain.RoomId
    ) -> ActiveRoomSessionSummary:
        async with self._session_maker.begin() as session:
            projection = await self._read_repo.active_room_session_summary(
                session, room_id=room_id
            )
        if projection is None:
            raise errors.StudyRoomNotFound(str(room_id))
        return ActiveRoomSessionSummary(
            active_members=projection.active_members,
            longest_sessions=tuple(
                LongestActiveSessionView(
                    user_id=row.user_id,
                    session_time_min=row.session_time_min,
                )
                for row in projection.longest_sessions
            ),
        )

    async def get_active_session(
        self, actor: ActorContext, user_id: domain.UserId | None = None
    ) -> SessionView | None:
        requested_user = user_id or actor.user_id
        if requested_user != actor.user_id and not actor.is_platform_admin:
            raise errors.StudyAccessDenied("users may only view their own sessions")
        async with self._session_maker.begin() as session:
            study_session = await self._session_repo.get_active_for_user(
                session, requested_user
            )
        if study_session is None:
            return None
        return SessionView(
            session_id=study_session.session_id,
            room_id=study_session.room_id,
            user_id=study_session.user_id,
            status=study_session.status,
            started_at=study_session.started_at,
            completed_at=study_session.completed_at,
            catalog_id=study_session.catalog_id,
            plan_block_id=study_session.plan_block_id,
        )

    async def _required_room(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.StudyRoom:
        room = await self._room_repo.get_by_id(session, room_id)
        if room is None:
            raise errors.StudyRoomNotFound(str(room_id))

        return room

    @staticmethod
    def _assert_can_view_room(
        room: domain.StudyRoom,
        actor: ActorContext | None,
    ) -> None:
        if actor is not None and actor.is_platform_admin:
            return
        is_public = (
            room.status is domain.RoomStatus.ACTIVE
            and room.visibility is domain.RoomVisibility.VISIBLE
        )
        if is_public:
            return
        if actor is None or room.active_membership(actor.user_id) is None:
            raise errors.StudyAccessDenied("room is not publicly visible")

    @staticmethod
    def _assert_active_member_or_platform_admin(
        room: domain.StudyRoom, actor: ActorContext
    ) -> None:
        if actor.is_platform_admin:
            return
        if room.active_membership(actor.user_id) is None:
            raise errors.StudyAccessDenied("active room membership required")

    @staticmethod
    def _is_room_moderator(room: domain.StudyRoom, user_id: domain.UserId) -> bool:
        membership = room.active_membership(user_id)
        return membership is not None and membership.role in (
            domain.MembershipRole.OWNER,
            domain.MembershipRole.ADMIN,
        )

    @staticmethod
    def _session_view(row: StudySessionModel) -> SessionView:
        return SessionView(
            session_id=domain.SessionId(row.id),
            room_id=domain.RoomId(row.room_id),
            user_id=domain.UserId(row.user_id),
            status=domain.StudySessionStatus(row.status),
            started_at=row.started_at,
            completed_at=row.completed_at,
            catalog_id=(
                domain.CatalogId(row.catalog_id) if row.catalog_id is not None else None
            ),
            plan_block_id=(
                domain.PlanBlockId(row.plan_block_id)
                if row.plan_block_id is not None
                else None
            ),
        )
