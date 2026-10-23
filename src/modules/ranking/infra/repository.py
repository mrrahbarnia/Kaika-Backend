from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import CTE

from .. import domain
from .db_models import (
    RankingConsistencyContributionModel,
    RankingEventReceiptModel,
    RankingLeaderboardModel,
    RankingRoomMemberModel,
    RankingRoomModel,
    RankingStudyContributionModel,
)

_TEHRAN = ZoneInfo(domain.TEHRAN_TIMEZONE_NAME)


@dataclass(frozen=True)
class RankingRoomRecord:
    status: domain.RankingRoomStatus | None


@dataclass(frozen=True)
class RankedScoreRecord:
    rank: int
    position: int
    user_id: domain.UserId
    score: int


class PostgresRankingRepository:
    async def record_receipt(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        consumer_name: str,
        processed_at: datetime,
    ) -> bool:
        """
        INSERT INTO ranking_event_receipts (event_id, consumer_name, processed_at)
        VALUES (:event_id, :consumer_name, :processed_at)
        ON CONFLICT DO NOTHING
        RETURNING ranking_event_receipts.event_id;
        """
        statement = (
            pg_insert(RankingEventReceiptModel)
            .values(
                {
                    RankingEventReceiptModel.event_id: event_id,
                    RankingEventReceiptModel.consumer_name: consumer_name,
                    RankingEventReceiptModel.processed_at: processed_at,
                }
            )
            .on_conflict_do_nothing()
            .returning(RankingEventReceiptModel.event_id)
        )
        return await session.scalar(statement) is not None

    async def ensure_room(self, session: AsyncSession, room_id: domain.RoomId) -> None:
        """
        INSERT INTO ranking_rooms (room_id, status, created_at, lifecycle_occurred_at, lifecycle_event_id)
        VALUES (:room_id, NULL, NULL, NULL, NULL)
        ON CONFLICT DO NOTHING;
        """
        await session.execute(
            pg_insert(RankingRoomModel)
            .values(
                {
                    RankingRoomModel.room_id: room_id,
                    RankingRoomModel.status: None,
                    RankingRoomModel.created_at: None,
                    RankingRoomModel.lifecycle_occurred_at: None,
                    RankingRoomModel.lifecycle_event_id: None,
                }
            )
            .on_conflict_do_nothing()
        )

    async def project_room_lifecycle(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        status: domain.RankingRoomStatus,
        occurred_at: datetime,
        event_id: UUID,
        created_at: datetime | None = None,
    ) -> None:
        """
        INSERT INTO ranking_rooms (room_id, status, created_at, lifecycle_occurred_at, lifecycle_event_id)
        VALUES (:room_id, :status, :created_at, :occurred_at, :event_id)
        ON CONFLICT (room_id) DO UPDATE SET
            status = CASE
                WHEN ranking_rooms.lifecycle_occurred_at IS NULL
                     OR EXCLUDED.lifecycle_occurred_at > ranking_rooms.lifecycle_occurred_at
                     OR (EXCLUDED.lifecycle_occurred_at = ranking_rooms.lifecycle_occurred_at
                         AND EXCLUDED.lifecycle_event_id > ranking_rooms.lifecycle_event_id)
                THEN EXCLUDED.status
                ELSE ranking_rooms.status
            END,
            created_at = COALESCE(ranking_rooms.created_at, EXCLUDED.created_at),
            lifecycle_occurred_at = CASE
                WHEN ranking_rooms.lifecycle_occurred_at IS NULL
                     OR EXCLUDED.lifecycle_occurred_at > ranking_rooms.lifecycle_occurred_at
                     OR (EXCLUDED.lifecycle_occurred_at = ranking_rooms.lifecycle_occurred_at
                         AND EXCLUDED.lifecycle_event_id > ranking_rooms.lifecycle_event_id)
                THEN EXCLUDED.lifecycle_occurred_at
                ELSE ranking_rooms.lifecycle_occurred_at
            END,
            lifecycle_event_id = CASE
                WHEN ranking_rooms.lifecycle_occurred_at IS NULL
                     OR EXCLUDED.lifecycle_occurred_at > ranking_rooms.lifecycle_occurred_at
                     OR (EXCLUDED.lifecycle_occurred_at = ranking_rooms.lifecycle_occurred_at
                         AND EXCLUDED.lifecycle_event_id > ranking_rooms.lifecycle_event_id)
                THEN EXCLUDED.lifecycle_event_id
                ELSE ranking_rooms.lifecycle_event_id
            END;
        """
        statement = pg_insert(RankingRoomModel).values(
            {
                RankingRoomModel.room_id: room_id,
                RankingRoomModel.status: status,
                RankingRoomModel.created_at: created_at,
                RankingRoomModel.lifecycle_occurred_at: occurred_at,
                RankingRoomModel.lifecycle_event_id: event_id,
            }
        )

        newer = sa.or_(
            RankingRoomModel.lifecycle_occurred_at.is_(None),
            statement.excluded.lifecycle_occurred_at
            > RankingRoomModel.lifecycle_occurred_at,
            sa.and_(
                statement.excluded.lifecycle_occurred_at
                == RankingRoomModel.lifecycle_occurred_at,
                statement.excluded.lifecycle_event_id
                > RankingRoomModel.lifecycle_event_id,
            ),
        )

        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[RankingRoomModel.room_id],
                set_={
                    RankingRoomModel.status: sa.case(
                        (newer, statement.excluded.status),
                        else_=RankingRoomModel.status,
                    ),
                    RankingRoomModel.created_at: sa.func.coalesce(
                        RankingRoomModel.created_at, statement.excluded.created_at
                    ),
                    RankingRoomModel.lifecycle_occurred_at: sa.case(
                        (newer, statement.excluded.lifecycle_occurred_at),
                        else_=RankingRoomModel.lifecycle_occurred_at,
                    ),
                    RankingRoomModel.lifecycle_event_id: sa.case(
                        (newer, statement.excluded.lifecycle_event_id),
                        else_=RankingRoomModel.lifecycle_event_id,
                    ),
                },
            )
        )

    async def ensure_default_leaderboards(
        self,
        session: AsyncSession,
        *,
        overall_study_time_id: domain.LeaderboardId,
        progression_id: domain.LeaderboardId,
        room_id: domain.RoomId,
        created_at: datetime,
    ) -> None:
        """
        INSERT INTO ranking_leaderboards (id, room_id, kind, enabled, created_at)
        VALUES
            (:overall_study_time_id, :room_id, 'OVERALL_STUDY_TIME', TRUE, :created_at),
            (:progression_id, :room_id, 'PROGRESSION', TRUE, :created_at)
        ON CONFLICT (room_id, kind) DO NOTHING;
        """
        await session.execute(
            pg_insert(RankingLeaderboardModel)
            .values(
                [
                    {
                        RankingLeaderboardModel.id: overall_study_time_id,
                        RankingLeaderboardModel.room_id: room_id,
                        RankingLeaderboardModel.kind: domain.LeaderboardKind.OVERALL_STUDY_TIME,
                        RankingLeaderboardModel.enabled: True,
                        RankingLeaderboardModel.created_at: created_at,
                    },
                    {
                        RankingLeaderboardModel.id: progression_id,
                        RankingLeaderboardModel.room_id: room_id,
                        RankingLeaderboardModel.kind: domain.LeaderboardKind.PROGRESSION,
                        RankingLeaderboardModel.enabled: True,
                        RankingLeaderboardModel.created_at: created_at,
                    },
                ]
            )
            .on_conflict_do_nothing(
                index_elements=[
                    RankingLeaderboardModel.room_id,
                    RankingLeaderboardModel.kind,
                ]
            )
        )

    async def project_membership(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        user_id: domain.UserId,
        status: domain.RankingMembershipStatus,
        occurred_at: datetime,
        event_id: UUID,
    ) -> None:
        """
        INSERT INTO ranking_room_members (room_id, user_id, status, latest_joined_at, membership_occurred_at, membership_event_id)
        VALUES (:room_id, :user_id, :status, :latest_joined_at, :occurred_at, :event_id)
        ON CONFLICT (room_id, user_id) DO UPDATE SET
            status = EXCLUDED.status,
            latest_joined_at = COALESCE(EXCLUDED.latest_joined_at, ranking_room_members.latest_joined_at),
            membership_occurred_at = EXCLUDED.membership_occurred_at,
            membership_event_id = EXCLUDED.membership_event_id
        WHERE EXCLUDED.membership_occurred_at > ranking_room_members.membership_occurred_at
           OR (EXCLUDED.membership_occurred_at = ranking_room_members.membership_occurred_at
               AND EXCLUDED.membership_event_id > ranking_room_members.membership_event_id);
        """
        latest_joined_at = (
            occurred_at if status is domain.RankingMembershipStatus.ACTIVE else None
        )

        statement = pg_insert(RankingRoomMemberModel).values(
            {
                RankingRoomMemberModel.room_id: room_id,
                RankingRoomMemberModel.user_id: user_id,
                RankingRoomMemberModel.status: status,
                RankingRoomMemberModel.latest_joined_at: latest_joined_at,
                RankingRoomMemberModel.membership_occurred_at: occurred_at,
                RankingRoomMemberModel.membership_event_id: event_id,
            }
        )
        newer = sa.or_(
            statement.excluded.membership_occurred_at
            > RankingRoomMemberModel.membership_occurred_at,
            sa.and_(
                statement.excluded.membership_occurred_at
                == RankingRoomMemberModel.membership_occurred_at,
                statement.excluded.membership_event_id
                > RankingRoomMemberModel.membership_event_id,
            ),
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[
                    RankingRoomMemberModel.room_id,
                    RankingRoomMemberModel.user_id,
                ],
                set_={
                    RankingRoomMemberModel.status: statement.excluded.status,
                    RankingRoomMemberModel.latest_joined_at: sa.func.coalesce(
                        statement.excluded.latest_joined_at,
                        RankingRoomMemberModel.latest_joined_at,
                    ),
                    RankingRoomMemberModel.membership_occurred_at: (
                        statement.excluded.membership_occurred_at
                    ),
                    RankingRoomMemberModel.membership_event_id: (
                        statement.excluded.membership_event_id
                    ),
                },
                where=newer,
            )
        )

    async def add_contribution(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        session_id: domain.SessionId,
        room_id: domain.RoomId,
        user_id: domain.UserId,
        started_at: datetime,
        completed_at: datetime,
    ) -> None:
        """
        INSERT INTO ranking_study_contributions (session_id, source_event_id, room_id, user_id, started_at, completed_at)
        VALUES (:session_id, :event_id, :room_id, :user_id, :started_at, :completed_at)
        ON CONFLICT DO NOTHING;
        """
        await session.execute(
            pg_insert(RankingStudyContributionModel)
            .values(
                {
                    RankingStudyContributionModel.session_id: session_id,
                    RankingStudyContributionModel.source_event_id: event_id,
                    RankingStudyContributionModel.room_id: room_id,
                    RankingStudyContributionModel.user_id: user_id,
                    RankingStudyContributionModel.started_at: started_at,
                    RankingStudyContributionModel.completed_at: completed_at,
                }
            )
            .on_conflict_do_nothing()
        )

    async def add_consistency_contribution(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        user_id: domain.UserId,
        activity_date: date,
        streak_days: int,
    ) -> None:
        """
        INSERT INTO ranking_consistency_contributions (source_event_id, user_id, activity_date, streak_days)
        VALUES (:event_id, :user_id, :activity_date, :streak_days)
        ON CONFLICT DO NOTHING;
        """
        await session.execute(
            pg_insert(RankingConsistencyContributionModel)
            .values(
                {
                    RankingConsistencyContributionModel.source_event_id: event_id,
                    RankingConsistencyContributionModel.user_id: user_id,
                    RankingConsistencyContributionModel.activity_date: activity_date,
                    RankingConsistencyContributionModel.streak_days: streak_days,
                }
            )
            .on_conflict_do_nothing()
        )

    async def get_room(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> RankingRoomRecord | None:
        """
        SELECT ranking_rooms.status
        FROM ranking_rooms
        WHERE ranking_rooms.room_id = :room_id
          AND ranking_rooms.created_at IS NOT NULL;
        """
        row = (
            (
                await session.execute(
                    sa.select(RankingRoomModel.status).where(
                        RankingRoomModel.room_id == room_id,
                        RankingRoomModel.created_at.is_not(None),
                    )
                )
            )
            .tuples()
            .one_or_none()
        )

        if row is None:
            return None

        (room_status,) = row
        return RankingRoomRecord(
            status=(
                domain.RankingRoomStatus(room_status)
                if room_status is not None
                else None
            )
        )

    async def has_leaderboard(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        kind: domain.LeaderboardKind,
    ) -> bool:
        """
        SELECT ranking_leaderboards.id
        FROM ranking_leaderboards
        WHERE ranking_leaderboards.room_id = :room_id
          AND ranking_leaderboards.kind = :kind
          AND ranking_leaderboards.enabled IS TRUE;
        """
        found = await session.scalar(
            sa.select(RankingLeaderboardModel.id).where(
                RankingLeaderboardModel.room_id == room_id,
                RankingLeaderboardModel.kind == kind,
                RankingLeaderboardModel.enabled.is_(True),
            )
        )
        return found is not None

    async def is_active_member(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        user_id: domain.UserId,
    ) -> bool:
        """
        SELECT ranking_room_members.user_id
        FROM ranking_room_members
        WHERE ranking_room_members.room_id = :room_id
          AND ranking_room_members.user_id = :user_id
          AND ranking_room_members.status = 'ACTIVE'
          AND ranking_room_members.latest_joined_at IS NOT NULL;
        """
        found = await session.scalar(
            sa.select(RankingRoomMemberModel.user_id).where(
                RankingRoomMemberModel.room_id == room_id,
                RankingRoomMemberModel.user_id == user_id,
                RankingRoomMemberModel.status == domain.RankingMembershipStatus.ACTIVE,
                RankingRoomMemberModel.latest_joined_at.is_not(None),
            )
        )
        return found is not None

    async def ranked_study_time_scores(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        starts_at: datetime,
        ends_at: datetime,
        calculated_at: datetime,
        limit: int,
        focus_user_id: domain.UserId | None,
    ) -> list[RankedScoreRecord]:
        """
        WITH ranking_study_time_scores AS (
            SELECT
                ranking_room_members.user_id AS user_id,
                CAST(FLOOR(COALESCE(SUM(
                    CASE
                        WHEN ranking_study_contributions.session_id IS NOT NULL THEN
                            GREATEST(EXTRACT(epoch FROM LEAST(ranking_study_contributions.completed_at, :ends_at, :calculated_at)
                                                     - GREATEST(ranking_study_contributions.started_at, ranking_room_members.latest_joined_at, :starts_at)), 0)
                        ELSE 0
                    END
                ), 0)) AS BIGINT) AS score
            FROM ranking_room_members
            LEFT OUTER JOIN ranking_study_contributions
                ON ranking_study_contributions.room_id = ranking_room_members.room_id
                AND ranking_study_contributions.user_id = ranking_room_members.user_id
                AND ranking_study_contributions.completed_at > :starts_at
                AND ranking_study_contributions.started_at < :ends_at
                AND ranking_study_contributions.started_at < :calculated_at
                AND ranking_study_contributions.completed_at > ranking_room_members.latest_joined_at
            WHERE ranking_room_members.room_id = :room_id
              AND ranking_room_members.status = 'ACTIVE'
              AND ranking_room_members.latest_joined_at IS NOT NULL
            GROUP BY ranking_room_members.user_id
        ),
        ranked_scores AS (
            SELECT
                ranking_study_time_scores.user_id,
                ranking_study_time_scores.score,
                RANK() OVER (ORDER BY ranking_study_time_scores.score DESC) AS rank,
                ROW_NUMBER() OVER (ORDER BY ranking_study_time_scores.score DESC, ranking_study_time_scores.user_id) AS position
            FROM ranking_study_time_scores
        )
        SELECT ranked_scores.user_id, ranked_scores.score, ranked_scores.rank, ranked_scores.position
        FROM ranked_scores
        WHERE ranked_scores.position <= :limit
           OR ranked_scores.position BETWEEN (SELECT position FROM ranked_scores WHERE user_id = :focus_user_id) - 1
                                        AND (SELECT position FROM ranked_scores WHERE user_id = :focus_user_id) + 1
        ORDER BY ranked_scores.position;
        """
        effective_end = sa.func.least(
            RankingStudyContributionModel.completed_at,
            ends_at,
            calculated_at,
        )
        effective_start = sa.func.greatest(
            RankingStudyContributionModel.started_at,
            RankingRoomMemberModel.latest_joined_at,
            starts_at,
        )
        overlap_seconds = sa.case(
            (
                RankingStudyContributionModel.session_id.is_not(None),
                sa.func.greatest(
                    sa.extract("epoch", effective_end - effective_start), 0
                ),
            ),
            else_=0,
        )
        score = sa.cast(
            sa.func.floor(sa.func.coalesce(sa.func.sum(overlap_seconds), 0)),
            sa.BigInteger,
        ).label("score")
        contributions = sa.and_(
            RankingStudyContributionModel.room_id == RankingRoomMemberModel.room_id,
            RankingStudyContributionModel.user_id == RankingRoomMemberModel.user_id,
            RankingStudyContributionModel.completed_at > starts_at,
            RankingStudyContributionModel.started_at < ends_at,
            RankingStudyContributionModel.started_at < calculated_at,
            RankingStudyContributionModel.completed_at
            > RankingRoomMemberModel.latest_joined_at,
        )
        scores = (
            sa.select(
                RankingRoomMemberModel.user_id.label("user_id"),
                score,
            )
            .select_from(RankingRoomMemberModel)
            .outerjoin(RankingStudyContributionModel, contributions)
            .where(
                RankingRoomMemberModel.room_id == room_id,
                RankingRoomMemberModel.status == domain.RankingMembershipStatus.ACTIVE,
                RankingRoomMemberModel.latest_joined_at.is_not(None),
            )
            .group_by(RankingRoomMemberModel.user_id)
            .cte("ranking_study_time_scores")
        )
        return await self._ranked_scores(
            session, scores=scores, limit=limit, focus_user_id=focus_user_id
        )

    async def ranked_progression_scores(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        current_starts_at: datetime,
        current_calculated_at: datetime,
        previous_starts_at: datetime,
        previous_calculated_at: datetime,
        current_starts_on: date,
        current_calculated_on: date,
        previous_starts_on: date,
        previous_calculated_on: date,
        limit: int,
        focus_user_id: domain.UserId | None,
    ) -> list[RankedScoreRecord]:
        """
        WITH ranking_progression_members AS (
            SELECT room_members.user_id, room_members.latest_joined_at
            FROM ranking_room_members AS room_members
            WHERE room_members.room_id = :room_id
              AND room_members.status = 'ACTIVE'
              AND room_members.latest_joined_at IS NOT NULL
        ),
        ranking_progression_study_scores AS (
            SELECT
                members.user_id,
                CAST(FLOOR(COALESCE(SUM(current_study_overlap), 0)) AS BIGINT) AS current_score,
                CAST(FLOOR(COALESCE(SUM(previous_study_overlap), 0)) AS BIGINT) AS previous_score
            FROM ranking_progression_members AS members
            LEFT OUTER JOIN ranking_study_contributions
                ON ranking_study_contributions.room_id = :room_id
                AND ranking_study_contributions.user_id = members.user_id
                AND ranking_study_contributions.completed_at > :previous_starts_at
                AND ranking_study_contributions.started_at < :current_calculated_at
                AND ranking_study_contributions.completed_at > members.latest_joined_at
            GROUP BY members.user_id
        ),
        ranking_progression_consistency_scores AS (
            SELECT
                members.user_id,
                CAST(SUM(CASE WHEN activity_date >= :current_starts_on AND activity_date <= :current_calculated_on THEN 1 ELSE 0 END) AS BIGINT) AS current_score,
                CAST(SUM(CASE WHEN activity_date >= :previous_starts_on AND activity_date <= :previous_calculated_on THEN 1 ELSE 0 END) AS BIGINT) AS previous_score
            FROM ranking_progression_members AS members
            LEFT OUTER JOIN ranking_consistency_contributions
                ON ranking_consistency_contributions.user_id = members.user_id
                AND ranking_consistency_contributions.activity_date >= (members.latest_joined_at AT TIME ZONE 'Asia/Tehran')::date
                AND (activity_date BETWEEN :current_starts_on AND :current_calculated_on
                     OR activity_date BETWEEN :previous_starts_on AND :previous_calculated_on)
            GROUP BY members.user_id
        ),
        ranking_progression_scores AS (
            SELECT
                study_scores.user_id,
                CAST(ROUND((study_progression * 7000 + consistency_progression * 3000) / 10000) AS BIGINT) AS score
            FROM ranking_progression_study_scores AS study_scores
            JOIN ranking_progression_consistency_scores AS consistency_scores
                ON consistency_scores.user_id = study_scores.user_id
            WHERE study_scores.previous_score > 0 OR consistency_scores.previous_score > 0
        ),
        ranked_scores AS (
            SELECT
                ranking_progression_scores.user_id,
                ranking_progression_scores.score,
                RANK() OVER (ORDER BY ranking_progression_scores.score DESC) AS rank,
                ROW_NUMBER() OVER (ORDER BY ranking_progression_scores.score DESC, ranking_progression_scores.user_id) AS position
            FROM ranking_progression_scores
        )
        SELECT ranked_scores.user_id, ranked_scores.score, ranked_scores.rank, ranked_scores.position
        FROM ranked_scores
        WHERE ranked_scores.position <= :limit
           OR ranked_scores.position BETWEEN (SELECT position FROM ranked_scores WHERE user_id = :focus_user_id) - 1
                                        AND (SELECT position FROM ranked_scores WHERE user_id = :focus_user_id) + 1
        ORDER BY ranked_scores.position;
        """
        members = (
            sa.select(
                RankingRoomMemberModel.user_id.label("user_id"),
                RankingRoomMemberModel.latest_joined_at.label("latest_joined_at"),
            )
            .where(
                RankingRoomMemberModel.room_id == room_id,
                RankingRoomMemberModel.status == domain.RankingMembershipStatus.ACTIVE,
                RankingRoomMemberModel.latest_joined_at.is_not(None),
            )
            .cte("ranking_progression_members")
        )

        current_study_end = sa.func.least(
            RankingStudyContributionModel.completed_at,
            current_calculated_at,
        )
        current_study_start = sa.func.greatest(
            RankingStudyContributionModel.started_at,
            members.c.latest_joined_at,
            current_starts_at,
        )
        current_study_overlap = sa.case(
            (
                sa.and_(
                    RankingStudyContributionModel.session_id.is_not(None),
                    RankingStudyContributionModel.completed_at > current_starts_at,
                    RankingStudyContributionModel.started_at < current_calculated_at,
                ),
                sa.func.greatest(
                    sa.extract("epoch", current_study_end - current_study_start), 0
                ),
            ),
            else_=0,
        )
        previous_study_end = sa.func.least(
            RankingStudyContributionModel.completed_at,
            previous_calculated_at,
        )
        previous_study_start = sa.func.greatest(
            RankingStudyContributionModel.started_at,
            members.c.latest_joined_at,
            previous_starts_at,
        )
        previous_study_overlap = sa.case(
            (
                sa.and_(
                    RankingStudyContributionModel.session_id.is_not(None),
                    RankingStudyContributionModel.completed_at > previous_starts_at,
                    RankingStudyContributionModel.started_at < previous_calculated_at,
                ),
                sa.func.greatest(
                    sa.extract("epoch", previous_study_end - previous_study_start),
                    0,
                ),
            ),
            else_=0,
        )
        study_contributions = sa.and_(
            RankingStudyContributionModel.room_id == room_id,
            RankingStudyContributionModel.user_id == members.c.user_id,
            RankingStudyContributionModel.completed_at > previous_starts_at,
            RankingStudyContributionModel.started_at < current_calculated_at,
            RankingStudyContributionModel.completed_at > members.c.latest_joined_at,
        )
        study_scores = (
            sa.select(
                members.c.user_id,
                sa.cast(
                    sa.func.floor(
                        sa.func.coalesce(sa.func.sum(current_study_overlap), 0)
                    ),
                    sa.BigInteger,
                ).label("current_score"),
                sa.cast(
                    sa.func.floor(
                        sa.func.coalesce(sa.func.sum(previous_study_overlap), 0)
                    ),
                    sa.BigInteger,
                ).label("previous_score"),
            )
            .select_from(members)
            .outerjoin(RankingStudyContributionModel, study_contributions)
            .group_by(members.c.user_id)
            .cte("ranking_progression_study_scores")
        )

        joined_on = sa.cast(
            sa.func.timezone(
                domain.TEHRAN_TIMEZONE_NAME,
                members.c.latest_joined_at,
            ),
            sa.Date,
        )
        current_consistency_day = sa.and_(
            RankingConsistencyContributionModel.activity_date >= current_starts_on,
            RankingConsistencyContributionModel.activity_date <= current_calculated_on,
        )
        previous_consistency_day = sa.and_(
            RankingConsistencyContributionModel.activity_date >= previous_starts_on,
            RankingConsistencyContributionModel.activity_date <= previous_calculated_on,
        )
        consistency_contributions = sa.and_(
            RankingConsistencyContributionModel.user_id == members.c.user_id,
            RankingConsistencyContributionModel.activity_date >= joined_on,
            sa.or_(current_consistency_day, previous_consistency_day),
        )
        consistency_scores = (
            sa.select(
                members.c.user_id,
                sa.cast(
                    sa.func.sum(sa.case((current_consistency_day, 1), else_=0)),
                    sa.BigInteger,
                ).label("current_score"),
                sa.cast(
                    sa.func.sum(sa.case((previous_consistency_day, 1), else_=0)),
                    sa.BigInteger,
                ).label("previous_score"),
            )
            .select_from(members)
            .outerjoin(
                RankingConsistencyContributionModel,
                consistency_contributions,
            )
            .group_by(members.c.user_id)
            .cte("ranking_progression_consistency_scores")
        )

        study_denominator = sa.func.greatest(
            study_scores.c.current_score, study_scores.c.previous_score
        )
        study_progression = sa.case(
            (study_denominator == 0, sa.literal(0, type_=sa.Numeric())),
            else_=(
                sa.cast(
                    100
                    * (study_scores.c.current_score - study_scores.c.previous_score),
                    sa.Numeric(),
                )
                / study_denominator
            ),
        )

        consistency_denominator = sa.func.greatest(
            consistency_scores.c.current_score, consistency_scores.c.previous_score
        )
        consistency_progression = sa.case(
            (consistency_denominator == 0, sa.literal(0, type_=sa.Numeric())),
            else_=(
                sa.cast(
                    100
                    * (
                        consistency_scores.c.current_score
                        - consistency_scores.c.previous_score
                    ),
                    sa.Numeric(),
                )
                / consistency_denominator
            ),
        )

        weighted_score = (
            study_progression * domain.PROGRESSION_STUDY_TIME_WEIGHT_BASIS_POINTS
            + consistency_progression
            * domain.PROGRESSION_CONSISTENCY_WEIGHT_BASIS_POINTS
        )
        eligible = sa.or_(
            study_scores.c.previous_score > 0,
            consistency_scores.c.previous_score > 0,
        )
        score = sa.cast(
            sa.func.round(
                weighted_score / domain.PROGRESSION_TOTAL_WEIGHT_BASIS_POINTS
            ),
            sa.BigInteger,
        ).label("score")
        scores = (
            sa.select(study_scores.c.user_id, score)
            .join(
                consistency_scores,
                consistency_scores.c.user_id == study_scores.c.user_id,
            )
            .where(eligible)
            .cte("ranking_progression_scores")
        )
        return await self._ranked_scores(
            session, scores=scores, limit=limit, focus_user_id=focus_user_id
        )

    async def get_user_progression_contributions(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        user_id: domain.UserId,
        current_starts_at: datetime,
        current_calculated_at: datetime,
        previous_starts_at: datetime,
        previous_calculated_at: datetime,
        current_starts_on: date,
        current_calculated_on: date,
        previous_starts_on: date,
        previous_calculated_on: date,
    ) -> tuple[int, int, int, int] | None:
        """
        -- Query 1: Member Status Check
        SELECT ranking_room_members.status, ranking_room_members.latest_joined_at
        FROM ranking_room_members
        WHERE ranking_room_members.room_id = :room_id AND ranking_room_members.user_id = :user_id;

        -- Query 2: Study Contribution Overlap Seconds
        SELECT
            CAST(FLOOR(COALESCE(SUM(current_study_overlap), 0)) AS BIGINT) AS current_score,
            CAST(FLOOR(COALESCE(SUM(previous_study_overlap), 0)) AS BIGINT) AS previous_score
        FROM ranking_study_contributions
        WHERE ranking_study_contributions.room_id = :room_id
          AND ranking_study_contributions.user_id = :user_id
          AND ranking_study_contributions.completed_at > :previous_starts_at
          AND ranking_study_contributions.started_at < :current_calculated_at
          AND ranking_study_contributions.completed_at > :latest_joined_at;

        -- Query 3: Consistency Contribution Days
        SELECT
            CAST(COALESCE(SUM(CASE WHEN activity_date >= :current_starts_on AND activity_date <= :current_calculated_on THEN 1 ELSE 0 END), 0) AS BIGINT) AS current_score,
            CAST(COALESCE(SUM(CASE WHEN activity_date >= :previous_starts_on AND activity_date <= :previous_calculated_on THEN 1 ELSE 0 END), 0) AS BIGINT) AS previous_score
        FROM ranking_consistency_contributions
        WHERE ranking_consistency_contributions.user_id = :user_id
          AND ranking_consistency_contributions.activity_date >= :joined_on
          AND (activity_date BETWEEN :current_starts_on AND :current_calculated_on
               OR activity_date BETWEEN :previous_starts_on AND :previous_calculated_on);
        """
        member = (
            (
                await session.execute(
                    sa.select(
                        RankingRoomMemberModel.status,
                        RankingRoomMemberModel.latest_joined_at,
                    ).where(
                        RankingRoomMemberModel.room_id == room_id,
                        RankingRoomMemberModel.user_id == user_id,
                    )
                )
            )
            .tuples()
            .one_or_none()
        )

        if (
            member is None
            or member[0] is not domain.RankingMembershipStatus.ACTIVE
            or member[1] is None
        ):
            return None

        latest_joined_at = member[1]

        current_study_end = sa.func.least(
            RankingStudyContributionModel.completed_at,
            current_calculated_at,
        )
        current_study_start = sa.func.greatest(
            RankingStudyContributionModel.started_at,
            latest_joined_at,
            current_starts_at,
        )
        current_study_overlap = sa.case(
            (
                sa.and_(
                    RankingStudyContributionModel.session_id.is_not(None),
                    RankingStudyContributionModel.completed_at > current_starts_at,
                    RankingStudyContributionModel.started_at < current_calculated_at,
                ),
                sa.func.greatest(
                    sa.extract("epoch", current_study_end - current_study_start), 0
                ),
            ),
            else_=0,
        )
        previous_study_end = sa.func.least(
            RankingStudyContributionModel.completed_at,
            previous_calculated_at,
        )
        previous_study_start = sa.func.greatest(
            RankingStudyContributionModel.started_at,
            latest_joined_at,
            previous_starts_at,
        )
        previous_study_overlap = sa.case(
            (
                sa.and_(
                    RankingStudyContributionModel.session_id.is_not(None),
                    RankingStudyContributionModel.completed_at > previous_starts_at,
                    RankingStudyContributionModel.started_at < previous_calculated_at,
                ),
                sa.func.greatest(
                    sa.extract("epoch", previous_study_end - previous_study_start),
                    0,
                ),
            ),
            else_=0,
        )
        study_contributions = sa.and_(
            RankingStudyContributionModel.room_id == room_id,
            RankingStudyContributionModel.user_id == user_id,
            RankingStudyContributionModel.completed_at > previous_starts_at,
            RankingStudyContributionModel.started_at < current_calculated_at,
            RankingStudyContributionModel.completed_at > latest_joined_at,
        )
        study_row = (
            (
                await session.execute(
                    sa.select(
                        sa.cast(
                            sa.func.floor(
                                sa.func.coalesce(sa.func.sum(current_study_overlap), 0)
                            ),
                            sa.BigInteger,
                        ).label("current_score"),
                        sa.cast(
                            sa.func.floor(
                                sa.func.coalesce(sa.func.sum(previous_study_overlap), 0)
                            ),
                            sa.BigInteger,
                        ).label("previous_score"),
                    )
                    .select_from(RankingStudyContributionModel)
                    .where(study_contributions)
                )
            )
            .tuples()
            .one()
        )
        current_study_seconds = int(study_row[0])
        previous_study_seconds = int(study_row[1])

        joined_on = latest_joined_at.astimezone(_TEHRAN).date()
        current_consistency_day = sa.and_(
            RankingConsistencyContributionModel.activity_date >= current_starts_on,
            RankingConsistencyContributionModel.activity_date <= current_calculated_on,
        )
        previous_consistency_day = sa.and_(
            RankingConsistencyContributionModel.activity_date >= previous_starts_on,
            RankingConsistencyContributionModel.activity_date <= previous_calculated_on,
        )
        consistency_contributions = sa.and_(
            RankingConsistencyContributionModel.user_id == user_id,
            RankingConsistencyContributionModel.activity_date >= joined_on,
            sa.or_(current_consistency_day, previous_consistency_day),
        )
        consistency_row = (
            (
                await session.execute(
                    sa.select(
                        sa.cast(
                            sa.func.coalesce(
                                sa.func.sum(
                                    sa.case((current_consistency_day, 1), else_=0)
                                ),
                                0,
                            ),
                            sa.BigInteger,
                        ).label("current_score"),
                        sa.cast(
                            sa.func.coalesce(
                                sa.func.sum(
                                    sa.case((previous_consistency_day, 1), else_=0)
                                ),
                                0,
                            ),
                            sa.BigInteger,
                        ).label("previous_score"),
                    )
                    .select_from(RankingConsistencyContributionModel)
                    .where(consistency_contributions)
                )
            )
            .tuples()
            .one()
        )
        current_consistent_days = int(consistency_row[0])
        previous_consistent_days = int(consistency_row[1])

        return (
            current_study_seconds,
            previous_study_seconds,
            current_consistent_days,
            previous_consistent_days,
        )

    async def _ranked_scores(
        self,
        session: AsyncSession,
        *,
        scores: CTE,
        limit: int,
        focus_user_id: domain.UserId | None,
    ) -> list[RankedScoreRecord]:
        """
        WITH ranked_scores AS (
            SELECT
                scores.user_id,
                scores.score,
                RANK() OVER (ORDER BY scores.score DESC) AS rank,
                ROW_NUMBER() OVER (ORDER BY scores.score DESC, scores.user_id) AS position
            FROM scores
        )
        SELECT ranked_scores.user_id, ranked_scores.score, ranked_scores.rank, ranked_scores.position
        FROM ranked_scores
        WHERE ranked_scores.position <= :limit
           OR ranked_scores.position BETWEEN (SELECT position FROM ranked_scores WHERE user_id = :focus_user_id) - 1
                                        AND (SELECT position FROM ranked_scores WHERE user_id = :focus_user_id) + 1
        ORDER BY ranked_scores.position;
        """
        ranked = sa.select(
            scores.c.user_id,
            scores.c.score,
            sa.func.rank().over(order_by=scores.c.score.desc()).label("rank"),
            sa.func.row_number()
            .over(order_by=(scores.c.score.desc(), scores.c.user_id))
            .label("position"),
        ).cte("ranked_scores")
        selected = ranked.c.position <= limit
        if focus_user_id is not None:
            focus_position = (
                sa.select(ranked.c.position)
                .where(ranked.c.user_id == focus_user_id)
                .scalar_subquery()
            )
            selected = sa.or_(
                selected,
                ranked.c.position.between(focus_position - 1, focus_position + 1),
            )
        rows = (
            (
                await session.execute(
                    sa.select(ranked).where(selected).order_by(ranked.c.position)
                )
            )
            .tuples()
            .all()
        )
        return [
            RankedScoreRecord(
                rank=int(rank),
                position=int(position),
                user_id=domain.UserId(user_id),
                score=int(score),
            )
            for user_id, score, rank, position in rows
        ]
