import base64
import binascii
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TypedDict, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity.application import ActiveStudentProfileLookup

from .. import domain
from ..infra import StudyReadRepo, StudyRoomRepo
from . import errors
from .models import (
    ActiveRoomSessionSummary,
    ActorContext,
    CursorPage,
    DailyStudyStatistic,
    JoinRequestView,
    LongestActiveSessionView,
    MemberCountRoomSummary,
    MembershipView,
    MonthlyStudyStatistic,
    MonthlyStudyStatisticsView,
    NewestRoomSummary,
    OnlineMemberCountRoomSummary,
    RoomCallerStatus,
    RoomDetail,
    RoomDetailView,
    RoomNamesResult,
    RoomNameView,
    RoomPage,
    RoomSort,
    StudyStatisticsPeriod,
    StudyStatisticsView,
    WeeklyStudyStatisticsView,
)

_TEHRAN = ZoneInfo("Asia/Tehran")


def _utc_now() -> datetime:
    return datetime.now(UTC)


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
        read_repo: StudyReadRepo,
        session_maker: async_sessionmaker[AsyncSession],
        max_open_session_minutes: int,
        timer_grace_minutes: int,
        student_lookup: ActiveStudentProfileLookup,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._room_repo = room_repo
        self._read_repo = read_repo
        self._session_maker = session_maker
        self._max_open_session_minutes = max_open_session_minutes
        self._timer_grace_minutes = timer_grace_minutes
        self._student_lookup = student_lookup
        self._clock = clock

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

    async def get_room_names(
        self, room_ids: tuple[domain.RoomId, ...]
    ) -> RoomNamesResult:
        async with self._session_maker.begin() as session:
            rows = await self._read_repo.room_names(session, room_ids=room_ids)

        names_by_id: dict[domain.RoomId, str] = {row.room_id: row.name for row in rows}
        if len(names_by_id) != len(room_ids):
            raise errors.StudyRoomNotFound()

        return RoomNamesResult(
            items=tuple(
                RoomNameView(room_id=room_id, name=names_by_id[room_id])
                for room_id in room_ids
            )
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
            max_open_session_minutes=self._max_open_session_minutes,
            timer_grace_minutes=self._timer_grace_minutes,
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
            room = await self._required_room(
                session,
                room_id,
                user_id=actor.user_id if actor is not None else None,
            )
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
            room = await self._required_room(session, room_id, user_id=actor.user_id)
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
            room = await self._required_room(session, room_id, user_id=actor.user_id)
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
                session,
                room_id=room_id,
                max_open_session_minutes=self._max_open_session_minutes,
                timer_grace_minutes=self._timer_grace_minutes,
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

    async def _required_room(
        self,
        session: AsyncSession,
        room_id: domain.RoomId,
        *,
        user_id: domain.UserId | None,
    ) -> domain.StudyRoom:
        membership_user_ids = (user_id,) if user_id is not None else ()
        room = await self._room_repo.get_by_id(
            session, room_id, membership_user_ids=membership_user_ids
        )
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

    async def get_study_statistics(
        self,
        actor: ActorContext,
        *,
        period: StudyStatisticsPeriod,
    ) -> StudyStatisticsView:
        if not actor.is_student:
            raise errors.StudyAccessDenied(
                "only students can view their own study statistics"
            )

        return await self._calculate_statistics(actor.user_id, period=period)

    async def get_student_study_statistics(
        self,
        student_id: domain.UserId,
        period: StudyStatisticsPeriod,
    ) -> StudyStatisticsView:
        async with self._session_maker() as session:
            student_profile = await self._student_lookup.get_active_student_profile(
                session,
                student_id,
            )
            if student_profile is None:
                raise errors.StudyStudentNotFound("student not found")

        return await self._calculate_statistics(student_id, period=period)

    async def _calculate_statistics(
        self,
        user_id: domain.UserId,
        *,
        period: StudyStatisticsPeriod,
    ) -> StudyStatisticsView:
        now_utc = self._clock()
        now_tehran = now_utc.astimezone(_TEHRAN)

        if period is StudyStatisticsPeriod.WEEKLY:
            return await self._calculate_weekly_statistics(user_id, now_tehran)

        return await self._calculate_monthly_statistics(user_id, now_tehran)

    async def _calculate_weekly_statistics(
        self,
        user_id: domain.UserId,
        now_tehran: datetime,
    ) -> WeeklyStudyStatisticsView:
        today = now_tehran.date()
        date_slots: list[date] = [today - timedelta(days=i) for i in range(6, -1, -1)]
        start_date = date_slots[0]
        end_date = today + timedelta(days=1)

        start_utc = datetime.combine(start_date, time.min, tzinfo=_TEHRAN).astimezone(
            UTC
        )
        end_utc = datetime.combine(end_date, time.min, tzinfo=_TEHRAN).astimezone(UTC)

        async with self._session_maker() as session:
            projections = await self._read_repo.get_daily_study_statistics(
                session,
                user_id=user_id,
                started_at_from=start_utc,
                started_at_to=end_utc,
                timezone_name="Asia/Tehran",
            )

        daily_map: dict[date, int] = {
            proj.study_date: proj.total_minutes for proj in projections
        }
        items: list[DailyStudyStatistic] = [
            DailyStudyStatistic(
                date=slot,
                study_minutes=daily_map.get(slot, 0),
            )
            for slot in date_slots
        ]
        total_minutes = sum(item.study_minutes for item in items)
        return WeeklyStudyStatisticsView(
            total_minutes=total_minutes,
            items=items,
        )

    async def _calculate_monthly_statistics(
        self,
        user_id: domain.UserId,
        now_tehran: datetime,
    ) -> MonthlyStudyStatisticsView:
        current_year = now_tehran.year
        current_month = now_tehran.month

        month_slots: list[tuple[int, int]] = []
        for i in range(3, -1, -1):
            total_months = current_year * 12 + (current_month - 1) - i
            year = total_months // 12
            month = (total_months % 12) + 1
            month_slots.append((year, month))

        first_year, first_month = month_slots[0]
        start_date = date(first_year, first_month, 1)

        next_total_months = current_year * 12 + (current_month - 1) + 1
        next_year = next_total_months // 12
        next_month = (next_total_months % 12) + 1
        end_date = date(next_year, next_month, 1)

        start_utc = datetime.combine(start_date, time.min, tzinfo=_TEHRAN).astimezone(
            UTC
        )
        end_utc = datetime.combine(end_date, time.min, tzinfo=_TEHRAN).astimezone(UTC)

        async with self._session_maker() as session:
            projections = await self._read_repo.get_monthly_study_statistics(
                session,
                user_id=user_id,
                started_at_from=start_utc,
                started_at_to=end_utc,
                timezone_name="Asia/Tehran",
            )

        monthly_map: dict[tuple[int, int], int] = {
            (proj.study_year, proj.study_month): proj.total_minutes
            for proj in projections
        }
        items: list[MonthlyStudyStatistic] = [
            MonthlyStudyStatistic(
                year=year,
                month=month,
                study_minutes=monthly_map.get((year, month), 0),
            )
            for year, month in month_slots
        ]
        total_minutes = sum(item.study_minutes for item in items)
        return MonthlyStudyStatisticsView(
            total_minutes=total_minutes,
            items=items,
        )
