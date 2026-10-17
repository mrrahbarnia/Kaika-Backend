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
    PreviousWeekTopView,
    UserProgressionMetricsView,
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
        actor: ActorContext | None,
        *,
        room_id: domain.RoomId,
        limit: int = 20,
    ) -> LeaderboardPageView:
        return await self._leaderboard(
            actor,
            room_id=room_id,
            leaderboard=domain.LeaderboardKind.OVERALL_STUDY_TIME,
            limit=limit,
        )

    async def progression(
        self,
        actor: ActorContext | None,
        *,
        room_id: domain.RoomId,
        limit: int = 20,
    ) -> LeaderboardPageView:
        return await self._leaderboard(
            actor,
            room_id=room_id,
            leaderboard=domain.LeaderboardKind.PROGRESSION,
            limit=limit,
        )

    async def user_progression_metrics(
        self,
        actor: ActorContext,
        *,
        room_id: domain.RoomId,
    ) -> UserProgressionMetricsView:
        calculated_at = self._clock()
        window = domain.current_week_window(at=calculated_at)
        previous_window = domain.previous_week_window(window)
        previous_calculated_at = domain.corresponding_previous_week_at(at=calculated_at)

        async with self._session_maker.begin() as session:
            await self._authorize(session, actor=actor, room_id=room_id)
            if not await self._repo.has_leaderboard(
                session, room_id=room_id, kind=domain.LeaderboardKind.PROGRESSION
            ):
                raise errors.LeaderboardNotFound(
                    str(domain.LeaderboardKind.PROGRESSION)
                )

            contributions = await self._repo.get_user_progression_contributions(
                session,
                room_id=room_id,
                user_id=actor.user_id,
                current_starts_at=window.starts_at,
                current_calculated_at=calculated_at,
                previous_starts_at=previous_window.starts_at,
                previous_calculated_at=previous_calculated_at,
                current_starts_on=window.starts_at.astimezone(_TEHRAN).date(),
                current_calculated_on=calculated_at.astimezone(_TEHRAN).date(),
                previous_starts_on=previous_window.starts_at.astimezone(_TEHRAN).date(),
                previous_calculated_on=previous_calculated_at.astimezone(
                    _TEHRAN
                ).date(),
            )
            if contributions is None:
                return UserProgressionMetricsView(is_eligible=False)

            (
                current_study_seconds,
                previous_study_seconds,
                current_consistent_days,
                previous_consistent_days,
            ) = contributions

            if not domain.has_progression_baseline(
                (previous_study_seconds, previous_consistent_days)
            ):
                return UserProgressionMetricsView(is_eligible=False)

            domain_metrics = domain.calculate_user_progression_metrics(
                current_study_seconds=current_study_seconds,
                previous_study_seconds=previous_study_seconds,
                current_consistent_days=current_consistent_days,
                previous_consistent_days=previous_consistent_days,
            )

        if not domain_metrics.is_eligible:
            return UserProgressionMetricsView(is_eligible=False)

        return UserProgressionMetricsView(
            is_eligible=True,
            current_study_time_seconds=domain_metrics.current_study_time_seconds,
            previous_study_time_seconds=domain_metrics.previous_study_time_seconds,
            current_consistent_days=domain_metrics.current_consistent_days,
            previous_consistent_days=domain_metrics.previous_consistent_days,
            progression_score=domain_metrics.progression_score,
            calculated_at=calculated_at.astimezone(_TEHRAN),
            current_week_start=window.starts_at.astimezone(_TEHRAN),
            previous_week_start=previous_window.starts_at.astimezone(_TEHRAN),
        )

    async def _leaderboard(
        self,
        actor: ActorContext | None,
        *,
        room_id: domain.RoomId,
        leaderboard: domain.LeaderboardKind,
        limit: int,
    ) -> LeaderboardPageView:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        calculated_at = self._clock()
        window = domain.current_week_window(at=calculated_at)
        previous_window = domain.previous_week_window(window)
        previous_calculated_at = (
            domain.corresponding_previous_week_at(at=calculated_at)
            if leaderboard is domain.LeaderboardKind.PROGRESSION
            else previous_window.ends_at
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
                limit=limit,
                focus_user_id=actor.user_id if actor is not None else None,
            )

            previous_rows = await self._ranked_scores(
                session,
                leaderboard=leaderboard,
                room_id=room_id,
                window=previous_window,
                calculated_at=previous_calculated_at,
                limit=3,
                focus_user_id=None,
            )
            previous_rows = [row for row in previous_rows if row.score > 0]

        page_rows = [row for row in rows if row.position <= limit]
        context: CurrentUserContextView | None = None
        focused = (
            next((row for row in rows if row.user_id == actor.user_id), None)
            if actor is not None
            else None
        )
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
            score_unit=self._score_unit(leaderboard),
            week_start=window.starts_at.astimezone(_TEHRAN),
            week_end=window.ends_at.astimezone(_TEHRAN),
            calculated_at=calculated_at.astimezone(_TEHRAN),
            items=self._entry_views(page_rows),
            current_user_context=context,
            previous_week_top=PreviousWeekTopView(
                week_start=previous_window.starts_at.astimezone(_TEHRAN),
                week_end=previous_window.ends_at.astimezone(_TEHRAN),
                items=self._entry_views(previous_rows[:3]),
            ),
        )

    async def _authorize(
        self,
        session: AsyncSession,
        *,
        actor: ActorContext | None,
        room_id: domain.RoomId,
    ) -> None:
        room = await self._repo.get_room(session, room_id)

        if (room is None) or (room.status is None):
            raise errors.RankingRoomNotFound(str(room_id))

        if room.status is domain.RankingRoomStatus.SOFT_DELETED and (
            (actor is None) or (not actor.is_platform_admin)
        ):
            raise errors.RankingAccessDenied(
                "soft-deleted room requires a platform administrator"
            )

    async def _ranked_scores(
        self,
        session: AsyncSession,
        *,
        leaderboard: domain.LeaderboardKind,
        room_id: domain.RoomId,
        window: domain.WeekWindow,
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

        if leaderboard is domain.LeaderboardKind.PROGRESSION:
            previous_window = domain.previous_week_window(window)
            previous_calculated_at = domain.corresponding_previous_week_at(
                at=calculated_at
            )
            return await self._repo.ranked_progression_scores(
                session,
                room_id=room_id,
                current_starts_at=window.starts_at,
                current_calculated_at=calculated_at,
                previous_starts_at=previous_window.starts_at,
                previous_calculated_at=previous_calculated_at,
                current_starts_on=window.starts_at.astimezone(_TEHRAN).date(),
                current_calculated_on=calculated_at.astimezone(_TEHRAN).date(),
                previous_starts_on=(
                    previous_window.starts_at.astimezone(_TEHRAN).date()
                ),
                previous_calculated_on=(
                    previous_calculated_at.astimezone(_TEHRAN).date()
                ),
                limit=limit,
                focus_user_id=focus_user_id,
            )

        raise RuntimeError(f"unsupported leaderboard kind: {leaderboard.value}")

    @staticmethod
    def _score_unit(
        leaderboard: domain.LeaderboardKind,
    ) -> domain.LeaderboardScoreUnit:
        if leaderboard is domain.LeaderboardKind.OVERALL_STUDY_TIME:
            return domain.LeaderboardScoreUnit.SECONDS
        if leaderboard is domain.LeaderboardKind.PROGRESSION:
            return domain.LeaderboardScoreUnit.PERCENT
        raise RuntimeError(f"unsupported leaderboard kind: {leaderboard.value}")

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
