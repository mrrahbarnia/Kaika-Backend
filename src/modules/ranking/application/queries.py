import base64
import binascii
import json
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import PostgresRankingRepository, RankedScoreRecord
from . import errors
from .models import ActorContext, LeaderboardEntryView, LeaderboardPageView


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _encode_cursor(row: RankedScoreRecord) -> str:
    payload = json.dumps(
        {"score": row.study_time_seconds, "user_id": str(row.user_id)},
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode()


def _decode_cursor(value: str | None) -> tuple[int, domain.UserId] | None:
    if value is None:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(value.encode()).decode())
        if not isinstance(payload, dict):
            raise TypeError
        score = payload["score"]
        if not isinstance(score, int) or isinstance(score, bool) or score < 0:
            raise ValueError
        user_id = domain.UserId(UUID(payload["user_id"]))
    except (binascii.Error, KeyError, TypeError, ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid Ranking cursor") from error
    return score, user_id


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
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        decoded_cursor = _decode_cursor(cursor)
        calculated_at = self._clock()
        window = domain.current_period_window(period, at=calculated_at)

        async with self._session_maker.begin() as session:
            room = await self._repo.get_room(session, room_id)
            if room is None or room.status is None:
                raise errors.RankingRoomNotFound(str(room_id))
            if room.status is domain.RankingRoomStatus.SOFT_DELETED:
                if not actor.is_platform_admin:
                    raise errors.RankingAccessDenied(
                        "soft-deleted room requires a platform administrator"
                    )
            elif not actor.is_platform_admin and not await self._repo.is_active_member(
                session, room_id=room_id, user_id=actor.user_id
            ):
                raise errors.RankingAccessDenied("active room membership required")

            kind = domain.LeaderboardKind.OVERALL_STUDY_TIME
            if not await self._repo.has_leaderboard(
                session, room_id=room_id, kind=kind
            ):
                raise errors.LeaderboardNotFound(str(kind))
            rows = await self._repo.ranked_scores(
                session,
                room_id=room_id,
                starts_at=window.starts_at,
                ends_at=window.ends_at,
                calculated_at=calculated_at,
                cursor=decoded_cursor,
                limit=limit,
            )

        page_rows = rows[:limit]
        return LeaderboardPageView(
            leaderboard=kind,
            period=period,
            timezone=domain.TEHRAN_TIMEZONE_NAME,
            period_start=window.starts_at,
            period_end=window.ends_at,
            calculated_at=calculated_at,
            items=tuple(
                LeaderboardEntryView(
                    rank=row.rank,
                    user_id=domain.UserId(row.user_id),
                    study_time_seconds=row.study_time_seconds,
                )
                for row in page_rows
            ),
            next_cursor=_encode_cursor(page_rows[-1]) if len(rows) > limit else None,
        )
