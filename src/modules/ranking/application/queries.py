import base64
import binascii
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypedDict
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import PostgresRankingRepository, RankedScoreRecord
from . import errors
from .models import (
    ActorContext,
    LeaderboardEntryView,
    LeaderboardPageView,
    PreviousPeriodTopView,
)

_CURSOR_VERSION = 1
_TEHRAN = ZoneInfo(domain.TEHRAN_TIMEZONE_NAME)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class _LeaderboardCursor:
    room_id: domain.RoomId
    leaderboard: domain.LeaderboardKind
    period: domain.LeaderboardPeriod
    calculated_at: datetime
    score: int
    user_id: domain.UserId


class _CursorType(TypedDict):
    v: int
    room_id: str
    leaderboard: str
    period: str
    calculated_at: str
    score: int
    user_id: str


def _encode_cursor(
    row: RankedScoreRecord,
    *,
    room_id: domain.RoomId,
    leaderboard: domain.LeaderboardKind,
    period: domain.LeaderboardPeriod,
    calculated_at: datetime,
) -> str:
    payload = json.dumps(
        {
            "v": _CURSOR_VERSION,
            "room_id": str(room_id),
            "leaderboard": leaderboard.value,
            "period": period.value,
            "calculated_at": calculated_at.isoformat(),
            "score": row.score,
            "user_id": str(row.user_id),
        },
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode()


def _decode_cursor(
    value: str | None,
    *,
    room_id: domain.RoomId,
    leaderboard: domain.LeaderboardKind,
    period: domain.LeaderboardPeriod,
) -> _LeaderboardCursor | None:
    if value is None:
        return None
    try:
        payload: _CursorType = json.loads(
            base64.urlsafe_b64decode(value.encode()).decode()
        )
        if payload.get("v") != _CURSOR_VERSION:
            raise ValueError

        score = payload["score"]
        if (isinstance(score, bool)) or (score < 0):
            raise ValueError

        decoded = _LeaderboardCursor(
            room_id=domain.RoomId(UUID(payload["room_id"])),
            leaderboard=domain.LeaderboardKind(payload["leaderboard"]),
            period=domain.LeaderboardPeriod(payload["period"]),
            calculated_at=datetime.fromisoformat(payload["calculated_at"]),
            score=score,
            user_id=domain.UserId(UUID(payload["user_id"])),
        )
        offset = decoded.calculated_at.utcoffset()
        if (offset is None) or (offset.total_seconds() != 0):
            raise ValueError

        if (
            (decoded.room_id != room_id)
            or (decoded.leaderboard is not leaderboard)
            or (decoded.period is not period)
        ):
            raise ValueError

    except (
        binascii.Error,
        KeyError,
        TypeError,
        ValueError,
        UnicodeDecodeError,
    ) as error:
        raise ValueError("invalid Ranking cursor") from error

    return decoded


class RankingQueryService:
    def __init__(
        self,
        repo: PostgresRankingRepository,
        session_maker: async_sessionmaker[AsyncSession],
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._clock = clock

    async def overall_study_time(
        self,
        actor: ActorContext,
        *,
        room_id: domain.RoomId,
        period: domain.LeaderboardPeriod,
        cursor: str | None = None,
        limit: int = 20,
    ) -> LeaderboardPageView:
        return await self._leaderboard(
            actor,
            room_id=room_id,
            leaderboard=domain.LeaderboardKind.OVERALL_STUDY_TIME,
            period=period,
            cursor=cursor,
            limit=limit,
        )

    async def consistency(
        self,
        actor: ActorContext,
        *,
        room_id: domain.RoomId,
        period: domain.LeaderboardPeriod,
        cursor: str | None = None,
        limit: int = 20,
    ) -> LeaderboardPageView:
        return await self._leaderboard(
            actor,
            room_id=room_id,
            leaderboard=domain.LeaderboardKind.CONSISTENCY,
            period=period,
            cursor=cursor,
            limit=limit,
        )

    async def _leaderboard(
        self,
        actor: ActorContext,
        *,
        room_id: domain.RoomId,
        leaderboard: domain.LeaderboardKind,
        period: domain.LeaderboardPeriod,
        cursor: str | None,
        limit: int,
    ) -> LeaderboardPageView:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        decoded_cursor = _decode_cursor(
            cursor,
            room_id=room_id,
            leaderboard=leaderboard,
            period=period,
        )
        calculated_at = (
            decoded_cursor.calculated_at
            if decoded_cursor is not None
            else self._clock()
        )
        window = domain.current_period_window(period, at=calculated_at)
        previous_window = domain.previous_period_window(window)
        score_cursor: tuple[int, domain.UserId] | None = (
            (decoded_cursor.score, decoded_cursor.user_id)
            if decoded_cursor is not None
            else None
        )

        async with self._session_maker.begin() as session:
            await self._authorize(session, actor=actor, room_id=room_id)
            if not await self._repo.has_leaderboard(
                session, room_id=room_id, kind=leaderboard
            ):
                raise errors.LeaderboardNotFound(str(leaderboard))

            rows = await self._ranked_scores(
                session,
                leaderboard=leaderboard,
                room_id=room_id,
                window=window,
                calculated_at=calculated_at,
                cursor=score_cursor,
                limit=limit,
            )

            previous_rows = await self._ranked_scores(
                session,
                leaderboard=leaderboard,
                room_id=room_id,
                window=previous_window,
                calculated_at=previous_window.ends_at,
                cursor=None,
                limit=3,
            )
            previous_rows = [row for row in previous_rows if row.score > 0]

        page_rows = rows[:limit]
        return LeaderboardPageView(
            leaderboard=leaderboard,
            period=period,
            timezone=domain.TEHRAN_TIMEZONE_NAME,
            score_unit=(
                domain.LeaderboardScoreUnit.SECONDS
                if leaderboard is domain.LeaderboardKind.OVERALL_STUDY_TIME
                else domain.LeaderboardScoreUnit.DAYS
            ),
            period_start=window.starts_at.astimezone(_TEHRAN),
            period_end=window.ends_at.astimezone(_TEHRAN),
            calculated_at=calculated_at.astimezone(_TEHRAN),
            items=self._entry_views(page_rows),
            next_cursor=(
                _encode_cursor(
                    page_rows[-1],
                    room_id=room_id,
                    leaderboard=leaderboard,
                    period=period,
                    calculated_at=calculated_at,
                )
                if len(rows) > limit
                else None
            ),
            previous_period_top=PreviousPeriodTopView(
                period_start=previous_window.starts_at.astimezone(_TEHRAN),
                period_end=previous_window.ends_at.astimezone(_TEHRAN),
                items=self._entry_views(previous_rows[:3]),
            ),
        )

    async def _authorize(
        self,
        session: AsyncSession,
        *,
        actor: ActorContext,
        room_id: domain.RoomId,
    ) -> None:
        room = await self._repo.get_room(session, room_id)

        if (room is None) or (room.status is None):
            raise errors.RankingRoomNotFound(str(room_id))

        if room.status is domain.RankingRoomStatus.SOFT_DELETED:
            if not actor.is_platform_admin:
                raise errors.RankingAccessDenied(
                    "soft-deleted room requires a platform administrator"
                )

        elif (not actor.is_platform_admin) and (
            not await self._repo.is_active_member(
                session, room_id=room_id, user_id=actor.user_id
            )
        ):
            raise errors.RankingAccessDenied("active room membership required")

    async def _ranked_scores(
        self,
        session: AsyncSession,
        *,
        leaderboard: domain.LeaderboardKind,
        room_id: domain.RoomId,
        window: domain.PeriodWindow,
        calculated_at: datetime,
        cursor: tuple[int, domain.UserId] | None,
        limit: int,
    ) -> list[RankedScoreRecord]:
        if leaderboard is domain.LeaderboardKind.OVERALL_STUDY_TIME:
            return await self._repo.ranked_study_time_scores(
                session,
                room_id=room_id,
                starts_at=window.starts_at,
                ends_at=window.ends_at,
                calculated_at=calculated_at,
                cursor=cursor,
                limit=limit,
            )

        # TODO - Later when add other leaderboards we have to adjusted here
        return await self._repo.ranked_consistency_scores(
            session,
            room_id=room_id,
            starts_on=window.starts_at.astimezone(_TEHRAN).date(),
            ends_on=window.ends_at.astimezone(_TEHRAN).date(),
            calculated_on=calculated_at.astimezone(_TEHRAN).date(),
            cursor=cursor,
            limit=limit,
        )

    @staticmethod
    def _entry_views(
        rows: list[RankedScoreRecord],
    ) -> tuple[LeaderboardEntryView, ...]:
        return tuple(
            LeaderboardEntryView(
                rank=row.rank,
                user_id=row.user_id,
                score=row.score,
            )
            for row in rows
        )
