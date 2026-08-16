import base64
import binascii
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import StudyReadRepo, StudyRoomRepo, StudySessionRepo
from ..infra.db_models import StudySessionModel
from .models import (
    ActorContext,
    ContributionView,
    CursorPage,
    JoinRequestView,
    MembershipView,
    ProgressionView,
    RoomDetail,
    RoomSummary,
    SessionView,
)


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
    if timestamp.utcoffset() is None or timestamp.utcoffset().total_seconds() != 0:
        raise ValueError("invalid Study cursor timestamp")
    return timestamp, identifier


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
        *,
        text: str | None = None,
        category_ids: frozenset[domain.CategoryId] = frozenset(),
        join_policy: domain.RoomJoinPolicy | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> CursorPage[RoomSummary]:
        _validate_limit(limit)
        decoded_cursor = _decode_cursor(cursor)
        async with self._session_maker.begin() as session:
            rows = await self._read_repo.discover_rooms(
                session,
                now=datetime.now(UTC),
                text=text,
                category_ids=category_ids,
                join_policy=join_policy,
                cursor=decoded_cursor,
                limit=limit,
            )
        page_rows = rows[:limit]
        next_cursor = (
            _encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
            if len(rows) > limit
            else None
        )
        return CursorPage(
            items=tuple(
                RoomSummary(
                    room_id=domain.RoomId(row.id),
                    name=row.name,
                    description=row.description,
                    visibility=domain.RoomVisibility(row.visibility),
                    join_policy=domain.RoomJoinPolicy(row.join_policy),
                    capacity=row.capacity,
                    created_at=row.created_at,
                    closes_at=row.closes_at,
                )
                for row in page_rows
            ),
            next_cursor=next_cursor,
        )

    async def get_room(
        self, room_id: domain.RoomId, actor: ActorContext | None = None
    ) -> RoomDetail:
        async with self._session_maker.begin() as session:
            room = await self._required_room(session, room_id)
            self._assert_can_view_room(room, actor, datetime.now(UTC))
            reveal_invitation = actor is not None and (
                actor.is_platform_admin or self._is_room_moderator(room, actor.user_id)
            )
            return RoomDetail(
                room_id=room.room_id,
                owner_id=room.owner_id,
                name=room.name,
                description=room.description,
                visibility=room.visibility,
                join_policy=room.join_policy,
                capacity=room.capacity,
                status=room.status,
                category_ids=room.category_ids,
                invitation_code=room.invitation_code if reveal_invitation else None,
                created_at=room.created_at,
                closes_at=room.closes_at,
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
        async with self._session_maker.begin() as session:
            room = await self._required_room(session, room_id)
            self._assert_active_member_or_platform_admin(room, actor)
            rows = await self._read_repo.memberships(
                session,
                room_id=room_id,
                cursor=decoded_cursor,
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
        async with self._session_maker.begin() as session:
            room = await self._required_room(session, room_id)
            if not actor.is_platform_admin and not self._is_room_moderator(
                room, actor.user_id
            ):
                raise domain.StudyAccessDenied("room moderator required")
            rows = await self._read_repo.pending_requests(
                session,
                room_id=room_id,
                cursor=decoded_cursor,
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

    async def list_sessions(
        self,
        actor: ActorContext,
        *,
        user_id: domain.UserId | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> CursorPage[SessionView]:
        _validate_limit(limit)
        requested_user = user_id or actor.user_id
        if requested_user != actor.user_id and not actor.is_platform_admin:
            raise domain.StudyAccessDenied("users may only view their own sessions")
        decoded_cursor = _decode_cursor(cursor)
        async with self._session_maker.begin() as session:
            rows = await self._read_repo.sessions(
                session,
                user_id=requested_user,
                cursor=decoded_cursor,
                limit=limit,
            )
        page_rows = rows[:limit]
        next_cursor = (
            _encode_cursor(page_rows[-1].started_at, page_rows[-1].id)
            if len(rows) > limit
            else None
        )
        return CursorPage(
            items=tuple(self._session_view(row) for row in page_rows),
            next_cursor=next_cursor,
        )

    async def get_active_session(
        self, actor: ActorContext, user_id: domain.UserId | None = None
    ) -> SessionView | None:
        requested_user = user_id or actor.user_id
        if requested_user != actor.user_id and not actor.is_platform_admin:
            raise domain.StudyAccessDenied("users may only view their own sessions")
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
        )

    async def get_progression(
        self, actor: ActorContext, room_id: domain.RoomId
    ) -> ProgressionView:
        async with self._session_maker.begin() as session:
            room = await self._required_room(session, room_id)
            self._assert_active_member_or_platform_admin(room, actor)
            progression = await self._read_repo.progression(session, room_id)
            if progression is None:
                raise domain.StudyRoomNotFound(str(room_id))
            return ProgressionView(
                room_id=room_id,
                current_level=progression.current_level,
                total_contribution_xp=progression.total_contribution_xp,
            )

    async def list_contributions(
        self,
        actor: ActorContext,
        room_id: domain.RoomId,
        *,
        cursor: str | None = None,
        limit: int = 20,
    ) -> CursorPage[ContributionView]:
        _validate_limit(limit)
        decoded_cursor = _decode_cursor(cursor)
        async with self._session_maker.begin() as session:
            room = await self._required_room(session, room_id)
            self._assert_active_member_or_platform_admin(room, actor)
            rows = await self._read_repo.contributions(
                session,
                room_id=room_id,
                cursor=decoded_cursor,
                limit=limit,
            )
        page_rows = rows[:limit]
        next_cursor = (
            _encode_cursor(page_rows[-1].occurred_at, page_rows[-1].id)
            if len(rows) > limit
            else None
        )
        return CursorPage(
            items=tuple(
                ContributionView(
                    contribution_id=domain.ContributionId(row.id),
                    room_id=domain.RoomId(row.room_id),
                    user_id=domain.UserId(row.user_id),
                    xp_transaction_id=domain.XPTransactionId(
                        row.xp_transaction_id
                    ),
                    amount=row.amount,
                    occurred_at=row.occurred_at,
                )
                for row in page_rows
            ),
            next_cursor=next_cursor,
        )

    async def _required_room(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.StudyRoom:
        room = await self._room_repo.get(session, room_id)
        if room is None:
            raise domain.StudyRoomNotFound(str(room_id))
        return room

    @staticmethod
    def _assert_can_view_room(
        room: domain.StudyRoom,
        actor: ActorContext | None,
        now: datetime,
    ) -> None:
        if actor is not None and actor.is_platform_admin:
            return
        is_public = (
            room.status is domain.RoomStatus.ACTIVE
            and room.visibility is domain.RoomVisibility.VISIBLE
            and (room.closes_at is None or room.closes_at > now)
        )
        if is_public:
            return
        if actor is None or room.active_membership(actor.user_id) is None:
            raise domain.StudyAccessDenied("room is not publicly visible")

    @staticmethod
    def _assert_active_member_or_platform_admin(
        room: domain.StudyRoom, actor: ActorContext
    ) -> None:
        if actor.is_platform_admin:
            return
        if room.active_membership(actor.user_id) is None:
            raise domain.StudyAccessDenied("active room membership required")

    @staticmethod
    def _is_room_moderator(
        room: domain.StudyRoom, user_id: domain.UserId
    ) -> bool:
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
        )
