from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import CTE

from .. import domain
from .db_models import (
    RankingConsistencyContributionModel,
    RankingEventReceiptModel,
    RankingLeaderboardModel,
    RankingProgressionMetricModel,
    RankingRoomMemberModel,
    RankingRoomModel,
    RankingStudyContributionModel,
)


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
        consistency_id: domain.LeaderboardId,
        progression_id: domain.LeaderboardId,
        room_id: domain.RoomId,
        created_at: datetime,
    ) -> None:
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
                        RankingLeaderboardModel.id: consistency_id,
                        RankingLeaderboardModel.room_id: room_id,
                        RankingLeaderboardModel.kind: domain.LeaderboardKind.CONSISTENCY,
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

    async def get_progression_metric_weights(
        self, session: AsyncSession
    ) -> tuple[domain.ProgressionMetricWeight, ...]:
        rows = (
            (
                await session.execute(
                    sa.select(
                        RankingProgressionMetricModel.kind,
                        RankingProgressionMetricModel.weight_basis_points,
                    )
                    .where(RankingProgressionMetricModel.enabled.is_(True))
                    .order_by(RankingProgressionMetricModel.kind)
                )
            )
            .tuples()
            .all()
        )
        return tuple(
            domain.ProgressionMetricWeight(
                kind=domain.LeaderboardKind(kind),
                weight_basis_points=weight_basis_points,
            )
            for kind, weight_basis_points in rows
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

    async def ranked_consistency_scores(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        starts_on: date,
        ends_on: date,
        calculated_on: date,
        limit: int,
        focus_user_id: domain.UserId | None,
    ) -> list[RankedScoreRecord]:
        joined_on = sa.cast(
            sa.func.timezone(
                domain.TEHRAN_TIMEZONE_NAME,
                RankingRoomMemberModel.latest_joined_at,
            ),
            sa.Date,
        )
        contributions = sa.and_(
            RankingConsistencyContributionModel.user_id
            == RankingRoomMemberModel.user_id,
            RankingConsistencyContributionModel.activity_date >= starts_on,
            RankingConsistencyContributionModel.activity_date < ends_on,
            RankingConsistencyContributionModel.activity_date <= calculated_on,
            RankingConsistencyContributionModel.activity_date >= joined_on,
        )
        score = sa.cast(
            sa.func.count(RankingConsistencyContributionModel.source_event_id),
            sa.BigInteger,
        ).label("score")
        scores = (
            sa.select(
                RankingRoomMemberModel.user_id.label("user_id"),
                score,
            )
            .select_from(RankingRoomMemberModel)
            .outerjoin(RankingConsistencyContributionModel, contributions)
            .where(
                RankingRoomMemberModel.room_id == room_id,
                RankingRoomMemberModel.status == domain.RankingMembershipStatus.ACTIVE,
                RankingRoomMemberModel.latest_joined_at.is_not(None),
            )
            .group_by(RankingRoomMemberModel.user_id)
            .cte("ranking_consistency_scores")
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
        weights: tuple[domain.ProgressionMetricWeight, ...],
        limit: int,
        focus_user_id: domain.UserId | None,
    ) -> list[RankedScoreRecord]:
        members = (
            sa.select(
                RankingRoomMemberModel.user_id.label("user_id"),
                RankingRoomMemberModel.latest_joined_at.label("latest_joined_at"),
            )
            .where(
                RankingRoomMemberModel.room_id == room_id,
                RankingRoomMemberModel.status
                == domain.RankingMembershipStatus.ACTIVE,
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
            RankingConsistencyContributionModel.activity_date
            <= previous_calculated_on,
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

        metric_scores: dict[
            domain.LeaderboardKind,
            tuple[ColumnElement[Any], ColumnElement[Any]],
        ] = {
            domain.LeaderboardKind.OVERALL_STUDY_TIME: (
                study_scores.c.current_score,
                study_scores.c.previous_score,
            ),
            domain.LeaderboardKind.CONSISTENCY: (
                consistency_scores.c.current_score,
                consistency_scores.c.previous_score,
            ),
        }
        weighted_score: ColumnElement[Any] = sa.literal(0, type_=sa.Numeric())
        eligible: ColumnElement[bool] = sa.false()
        for weight in weights:
            try:
                current_score, previous_score = metric_scores[weight.kind]
            except KeyError as error:
                raise RuntimeError(
                    f"unsupported progression metric: {weight.kind.value}"
                ) from error
            denominator = sa.func.greatest(current_score, previous_score)
            metric_progression = sa.case(
                (denominator == 0, sa.literal(0, type_=sa.Numeric())),
                else_=(
                    sa.cast(100 * (current_score - previous_score), sa.Numeric())
                    / denominator
                ),
            )
            weighted_score = (
                weighted_score + metric_progression * weight.weight_basis_points
            )
            eligible = sa.or_(eligible, previous_score > 0)

        score = sa.cast(
            sa.func.round(weighted_score / 10_000),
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

    async def _ranked_scores(
        self,
        session: AsyncSession,
        *,
        scores: CTE,
        limit: int,
        focus_user_id: domain.UserId | None,
    ) -> list[RankedScoreRecord]:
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
