from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import PostgresRankingRepository, RankedScoreRecord
from . import errors
from .models import (
    ActorContext,
    CurrentUserContextView,
    LeaderboardEntryView,
    LeaderboardPageView,
    PreviousPeriodTopView,
)

_TEHRAN = ZoneInfo(domain.TEHRAN_TIMEZONE_NAME)


def _utc_now() -> datetime:
    return datetime.now(UTC)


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
        limit: int = 20,
    ) -> LeaderboardPageView:
        return await self._leaderboard(
            actor,
            room_id=room_id,
            leaderboard=domain.LeaderboardKind.OVERALL_STUDY_TIME,
            period=period,
            limit=limit,
        )

    async def consistency(
        self,
        actor: ActorContext,
        *,
        room_id: domain.RoomId,
        period: domain.LeaderboardPeriod,
        limit: int = 20,
    ) -> LeaderboardPageView:
        return await self._leaderboard(
            actor,
            room_id=room_id,
            leaderboard=domain.LeaderboardKind.CONSISTENCY,
            period=period,
            limit=limit,
        )

    async def _leaderboard(
        self,
        actor: ActorContext,
        *,
        room_id: domain.RoomId,
        leaderboard: domain.LeaderboardKind,
        period: domain.LeaderboardPeriod,
        limit: int,
    ) -> LeaderboardPageView:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        calculated_at = self._clock()
        window = domain.current_period_window(period, at=calculated_at)
        previous_window = domain.previous_period_window(window)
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
                limit=limit,
                focus_user_id=actor.user_id,
            )

            previous_rows = await self._ranked_scores(
                session,
                leaderboard=leaderboard,
                room_id=room_id,
                window=previous_window,
                calculated_at=previous_window.ends_at,
                limit=3,
                focus_user_id=None,
            )
            previous_rows = [row for row in previous_rows if row.score > 0]

        page_rows = [row for row in rows if row.position <= limit]
        context: CurrentUserContextView | None = None
        focused = next((row for row in rows if row.user_id == actor.user_id), None)
        if (focused is not None) and (focused.position > limit):
            upper = next(
                (row for row in rows if row.position == focused.position - 1), None
            )
            lower = next(
                (row for row in rows if row.position == focused.position + 1), None
            )
            context = CurrentUserContextView(
                upper=self._entry_view(upper),
                current=LeaderboardEntryView(
                    rank=focused.rank,
                    user_id=focused.user_id,
                    score=focused.score,
                ),
                lower=self._entry_view(lower),
            )
        return LeaderboardPageView(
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
            current_user_context=context,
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
        limit: int,
        focus_user_id: domain.UserId | None,
    ) -> list[RankedScoreRecord]:
        if leaderboard is domain.LeaderboardKind.OVERALL_STUDY_TIME:
            return await self._repo.ranked_study_time_scores(
                session,
                room_id=room_id,
                starts_at=window.starts_at,
                ends_at=window.ends_at,
                calculated_at=calculated_at,
                limit=limit,
                focus_user_id=focus_user_id,
            )

        # TODO - Later when add other leaderboards we have to adjusted here
        return await self._repo.ranked_consistency_scores(
            session,
            room_id=room_id,
            starts_on=window.starts_at.astimezone(_TEHRAN).date(),
            ends_on=window.ends_at.astimezone(_TEHRAN).date(),
            calculated_on=calculated_at.astimezone(_TEHRAN).date(),
            limit=limit,
            focus_user_id=focus_user_id,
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

    @staticmethod
    def _entry_view(row: RankedScoreRecord | None) -> LeaderboardEntryView | None:
        if row is None:
            return None
        return LeaderboardEntryView(rank=row.rank, user_id=row.user_id, score=row.score)
