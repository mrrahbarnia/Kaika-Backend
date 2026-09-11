from datetime import UTC, date, datetime
from uuid import UUID, uuid5

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import PostgresRankingRepository

_ROOM_CREATED_CONSUMER = "ranking.project_room_created"
_ROOM_LIFECYCLE_CONSUMER = "ranking.project_room_lifecycle"
_MEMBERSHIP_CONSUMER = "ranking.project_membership"
_SESSION_CONSUMER = "ranking.project_study_session"
_STREAK_CONSUMER = "ranking.project_streak_advanced"


class RankingProjectionService:
    def __init__(
        self,
        repo: PostgresRankingRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def project_room_created(
        self,
        *,
        event_id: UUID,
        room_id: domain.RoomId,
        owner_id: domain.UserId,
        occurred_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            if not await self._repo.record_receipt(
                session,
                event_id=event_id,
                consumer_name=_ROOM_CREATED_CONSUMER,
                processed_at=datetime.now(UTC),
            ):
                return

            await self._repo.project_room_lifecycle(
                session,
                room_id=room_id,
                status=domain.RankingRoomStatus.ACTIVE,
                occurred_at=occurred_at,
                event_id=event_id,
                created_at=occurred_at,
            )

            await self._repo.ensure_default_leaderboards(
                session,
                overall_study_time_id=domain.LeaderboardId(event_id),
                consistency_id=domain.LeaderboardId(
                    uuid5(event_id, domain.LeaderboardKind.CONSISTENCY.value)
                ),
                progression_id=domain.LeaderboardId(
                    uuid5(event_id, domain.LeaderboardKind.PROGRESSION.value)
                ),
                room_id=room_id,
                created_at=occurred_at,
            )

            await self._repo.project_membership(
                session,
                room_id=room_id,
                user_id=owner_id,
                status=domain.RankingMembershipStatus.ACTIVE,
                occurred_at=occurred_at,
                event_id=event_id,
            )

    async def project_room_lifecycle(
        self,
        *,
        event_id: UUID,
        room_id: domain.RoomId,
        status: domain.RankingRoomStatus,
        occurred_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            if not await self._repo.record_receipt(
                session,
                event_id=event_id,
                consumer_name=_ROOM_LIFECYCLE_CONSUMER,
                processed_at=datetime.now(UTC),
            ):
                return

            await self._repo.project_room_lifecycle(
                session,
                room_id=room_id,
                status=status,
                occurred_at=occurred_at,
                event_id=event_id,
            )

    async def project_membership(
        self,
        *,
        event_id: UUID,
        room_id: domain.RoomId,
        user_id: domain.UserId,
        status: domain.RankingMembershipStatus,
        occurred_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            if not await self._repo.record_receipt(
                session,
                event_id=event_id,
                consumer_name=_MEMBERSHIP_CONSUMER,
                processed_at=datetime.now(UTC),
            ):
                return

            await self._repo.ensure_room(session, room_id)

            await self._repo.project_membership(
                session,
                room_id=room_id,
                user_id=user_id,
                status=status,
                occurred_at=occurred_at,
                event_id=event_id,
            )

    async def project_study_session(
        self,
        *,
        event_id: UUID,
        session_id: domain.SessionId,
        room_id: domain.RoomId,
        user_id: domain.UserId,
        started_at: datetime | None,
        completed_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            if not await self._repo.record_receipt(
                session,
                event_id=event_id,
                consumer_name=_SESSION_CONSUMER,
                processed_at=datetime.now(UTC),
            ):
                return

            if started_at is None:
                return

            contribution = domain.StudyContribution(
                session_id=session_id,
                started_at=started_at,
                completed_at=completed_at,
            )
            await self._repo.ensure_room(session, room_id)

            await self._repo.add_contribution(
                session,
                event_id=event_id,
                session_id=contribution.session_id,
                room_id=room_id,
                user_id=user_id,
                started_at=contribution.started_at,
                completed_at=contribution.completed_at,
            )

    async def project_streak_advanced(
        self,
        *,
        event_id: UUID,
        user_id: domain.UserId,
        activity_date: date,
        streak_days: int,
    ) -> None:
        contribution = domain.ConsistencyContribution(
            activity_date=activity_date,
            streak_days=streak_days,
        )

        async with self._session_maker.begin() as session:
            if not await self._repo.record_receipt(
                session,
                event_id=event_id,
                consumer_name=_STREAK_CONSUMER,
                processed_at=datetime.now(UTC),
            ):
                return

            await self._repo.add_consistency_contribution(
                session,
                event_id=event_id,
                user_id=user_id,
                activity_date=contribution.activity_date,
                streak_days=contribution.streak_days,
            )
