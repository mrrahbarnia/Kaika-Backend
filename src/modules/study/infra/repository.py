from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import cast
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from src.shared.const import DBLock

from .. import domain
from .db_models import (
    RoomJoinRequestModel,
    RoomMembershipModel,
    StudyRoomConfigurationHistoryModel,
    StudyRoomModel,
    StudySessionModel,
    StudySessionReflectionModel,
    StudySessionReflectionSubjectModel,
)


def _fresh_active_session_condition(
    *, max_open_session_minutes: int, timer_grace_minutes: int
) -> ColumnElement[bool]:
    stale_at = sa.case(
        (
            StudySessionModel.mode == domain.StudySessionMode.TIMER,
            StudySessionModel.started_at
            + (StudySessionModel.planned_duration_minutes + timer_grace_minutes)
            * timedelta(minutes=1),
        ),
        else_=StudySessionModel.started_at
        + timedelta(minutes=max_open_session_minutes),
    )
    return sa.and_(
        StudySessionModel.status == domain.StudySessionStatus.ACTIVE,
        sa.func.current_timestamp() < stale_at,
    )


@dataclass(frozen=True)
class NewestRoomProjection:
    id: domain.RoomId
    name: str
    image: str
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    created_at: datetime


@dataclass(frozen=True)
class MemberCountRoomProjection(NewestRoomProjection):
    capacity: int | None
    member_count: int


@dataclass(frozen=True)
class OnlineMemberCountRoomProjection(NewestRoomProjection):
    online_member_count: int


@dataclass(frozen=True)
class CallerRoomStateProjection:
    room_id: domain.RoomId
    is_member: bool
    has_pending_request: bool


@dataclass(frozen=True)
class RoomDetailProjection:
    room_id: domain.RoomId
    name: str
    image: str
    description: str | None
    visibility: domain.RoomVisibility
    join_policy: domain.RoomJoinPolicy
    capacity: int | None
    invitation_code: str
    status: domain.RoomStatus
    role: domain.MembershipRole | None
    has_pending_join_request: bool | None
    member_count: int
    pending_join_request_count: int | None


@dataclass(frozen=True)
class LongestActiveSessionProjection:
    user_id: domain.UserId
    session_time_min: int


@dataclass(frozen=True)
class ActiveRoomSessionSummaryProjection:
    active_members: int
    longest_sessions: tuple[LongestActiveSessionProjection, ...]


@dataclass(frozen=True)
class SessionStartRoomProjection:
    room_id: domain.RoomId
    created_at: datetime
    status: domain.RoomStatus
    has_active_membership: bool


@dataclass(frozen=True)
class RoomNameProjection:
    room_id: domain.RoomId
    name: str


@dataclass(frozen=True)
class DailyStudyStatisticProjection:
    study_date: date
    total_minutes: int


@dataclass(frozen=True)
class MonthlyStudyStatisticProjection:
    study_year: int
    study_month: int
    total_minutes: int


class StudyRoomRepo:
    async def add(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        """
        INSERT INTO study_rooms (
            id, owner_id, name, image, description, visibility,
            join_policy, capacity, member_count, invitation_code,
            status, created_at, archived_at, deleted_at, deleted_by,
            configuration_version
        ) VALUES (
            :id, :owner_id, :name, :image, :description, :visibility,
            :join_policy, :capacity, :member_count, :invitation_code,
            :status, :created_at, :archived_at, :deleted_at, :deleted_by,
            :configuration_version
        );

        INSERT INTO study_room_configuration_history (
            room_id, revision, name, image, description,
            visibility, join_policy, capacity, changed_by, changed_at
        ) VALUES (
            :room_id, :revision, :name, :image, :description,
            :visibility, :join_policy, :capacity, :changed_by, :changed_at
        );

        -- If room.memberships:
        INSERT INTO study_room_memberships (
            room_id, user_id, joined_at, role, status, left_at
        ) VALUES (
            :room_id, :user_id, :joined_at, :role, :status, :left_at
        );

        -- If room.join_requests:
        INSERT INTO study_room_join_requests (
            id, room_id, user_id, requested_at, status, decided_at, decided_by
        ) VALUES (
            :id, :room_id, :user_id, :requested_at, :status, :decided_at, :decided_by
        );
        """
        await session.execute(
            sa.insert(StudyRoomModel).values(
                {
                    StudyRoomModel.id: room.room_id,
                    StudyRoomModel.owner_id: room.owner_id,
                    StudyRoomModel.name: room.name,
                    StudyRoomModel.image: room.image,
                    StudyRoomModel.description: room.description,
                    StudyRoomModel.visibility: room.visibility,
                    StudyRoomModel.join_policy: room.join_policy,
                    StudyRoomModel.capacity: room.capacity,
                    StudyRoomModel.member_count: room.active_member_count,
                    StudyRoomModel.invitation_code: room.invitation_code,
                    StudyRoomModel.status: room.status,
                    StudyRoomModel.created_at: room.created_at,
                    StudyRoomModel.archived_at: room.archived_at,
                    StudyRoomModel.deleted_at: room.deleted_at,
                    StudyRoomModel.deleted_by: room.deleted_by,
                    StudyRoomModel.configuration_version: room.configuration_version,
                }
            )
        )
        await session.execute(
            sa.insert(StudyRoomConfigurationHistoryModel).values(
                {
                    StudyRoomConfigurationHistoryModel.room_id: room.room_id,
                    StudyRoomConfigurationHistoryModel.revision: room.configuration_version,
                    StudyRoomConfigurationHistoryModel.name: room.name,
                    StudyRoomConfigurationHistoryModel.image: room.image,
                    StudyRoomConfigurationHistoryModel.description: room.description,
                    StudyRoomConfigurationHistoryModel.visibility: room.visibility,
                    StudyRoomConfigurationHistoryModel.join_policy: room.join_policy,
                    StudyRoomConfigurationHistoryModel.capacity: room.capacity,
                    StudyRoomConfigurationHistoryModel.changed_by: room.owner_id,
                    StudyRoomConfigurationHistoryModel.changed_at: room.created_at,
                }
            )
        )
        if room.memberships:
            await session.execute(
                sa.insert(RoomMembershipModel).values(
                    [
                        {
                            RoomMembershipModel.room_id: room.room_id,
                            RoomMembershipModel.user_id: item.user_id,
                            RoomMembershipModel.joined_at: item.joined_at,
                            RoomMembershipModel.role: item.role,
                            RoomMembershipModel.status: item.status,
                            RoomMembershipModel.left_at: item.left_at,
                        }
                        for item in room.memberships
                    ]
                )
            )
        if room.join_requests:
            await session.execute(
                sa.insert(RoomJoinRequestModel).values(
                    [
                        {
                            RoomJoinRequestModel.id: item.request_id,
                            RoomJoinRequestModel.room_id: room.room_id,
                            RoomJoinRequestModel.user_id: item.user_id,
                            RoomJoinRequestModel.requested_at: item.requested_at,
                            RoomJoinRequestModel.status: item.status,
                            RoomJoinRequestModel.decided_at: item.decided_at,
                            RoomJoinRequestModel.decided_by: item.decided_by,
                        }
                        for item in room.join_requests
                    ]
                )
            )

    async def get_by_id(
        self,
        session: AsyncSession,
        room_id: domain.RoomId,
        *,
        db_lock: DBLock | None = None,
        membership_user_ids: tuple[domain.UserId, ...] = (),
        pending_request_id: domain.JoinRequestId | None = None,
        pending_request_user_id: domain.UserId | None = None,
    ) -> domain.StudyRoom | None:
        """
        -- Optional lock:
        SELECT set_config('lock_timeout', :lock_timeout, true);

        SELECT
            id, owner_id, name, image, description,
            visibility, join_policy, capacity, member_count,
            invitation_code, status, created_at, archived_at,
            deleted_at, deleted_by, configuration_version
        FROM study_rooms
        WHERE id = :room_id
        FOR UPDATE [SKIP LOCKED];
        """
        statement = sa.select(StudyRoomModel).where(StudyRoomModel.id == room_id)

        if db_lock is not None and db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout", f"{db_lock.timeout_second}s", True
                    )
                )
            )
            statement = statement.with_for_update(skip_locked=db_lock.skip_locked)

        model = await session.scalar(statement)

        if model is None:
            return None

        return await self._hydrate(
            session,
            model,
            membership_user_ids=membership_user_ids,
            pending_request_id=pending_request_id,
            pending_request_user_id=pending_request_user_id,
        )

    async def get_session_start_room(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        user_id: domain.UserId,
    ) -> SessionStartRoomProjection | None:
        """
        SELECT
            study_rooms.id,
            study_rooms.created_at,
            study_rooms.status,
            EXISTS (
                SELECT 1
                FROM study_room_memberships
                WHERE study_room_memberships.room_id = study_rooms.id
                  AND study_room_memberships.user_id = :user_id
                  AND study_room_memberships.status = 'ACTIVE'
            ) AS has_active_membership
        FROM study_rooms
        WHERE study_rooms.id = :room_id;
        """
        has_active_membership = sa.exists().where(
            RoomMembershipModel.room_id == StudyRoomModel.id,
            RoomMembershipModel.user_id == user_id,
            RoomMembershipModel.status == domain.MembershipStatus.ACTIVE,
        )
        statement = sa.select(
            StudyRoomModel.id,
            StudyRoomModel.created_at,
            StudyRoomModel.status,
            has_active_membership,
        ).where(StudyRoomModel.id == room_id)
        row = (await session.execute(statement)).tuples().one_or_none()
        if row is None:
            return None

        selected_room_id, created_at, status, is_member = row
        return SessionStartRoomProjection(
            room_id=domain.RoomId(selected_room_id),
            created_at=created_at,
            status=status,
            has_active_membership=is_member,
        )

    async def update(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        """
        UPDATE study_rooms
        SET owner_id = :owner_id,
            name = :name,
            image = :image,
            description = :description,
            visibility = :visibility,
            join_policy = :join_policy,
            capacity = :capacity,
            member_count = :member_count,
            status = :status,
            archived_at = :archived_at,
            deleted_at = :deleted_at,
            deleted_by = :deleted_by,
            configuration_version = :configuration_version
        WHERE id = :room_id;

        -- If configuration event occurred:
        INSERT INTO study_room_configuration_history (
            room_id, revision, name, image, description,
            visibility, join_policy, capacity, changed_by, changed_at
        ) VALUES (
            :room_id, :revision, :name, :image, :description,
            :visibility, :join_policy, :capacity, :changed_by, :changed_at
        )
        ON CONFLICT (room_id, revision) DO NOTHING;

        -- If room.memberships:
        INSERT INTO study_room_memberships (
            room_id, user_id, joined_at, role, status, left_at
        ) VALUES (
            :room_id, :user_id, :joined_at, :role, :status, :left_at
        )
        ON CONFLICT (room_id, user_id, joined_at) DO UPDATE
        SET role = EXCLUDED.role,
            status = EXCLUDED.status,
            left_at = EXCLUDED.left_at;

        -- If room.join_requests:
        INSERT INTO study_room_join_requests (
            id, room_id, user_id, requested_at, status, decided_at, decided_by
        ) VALUES (
            :id, :room_id, :user_id, :requested_at, :status, :decided_at, :decided_by
        )
        ON CONFLICT (id) DO UPDATE
        SET status = EXCLUDED.status,
            decided_at = EXCLUDED.decided_at,
            decided_by = EXCLUDED.decided_by;
        """
        statement = (
            sa.update(StudyRoomModel)
            .where(StudyRoomModel.id == room.room_id)
            .values(
                {
                    StudyRoomModel.owner_id: room.owner_id,
                    StudyRoomModel.name: room.name,
                    StudyRoomModel.image: room.image,
                    StudyRoomModel.description: room.description,
                    StudyRoomModel.visibility: room.visibility,
                    StudyRoomModel.join_policy: room.join_policy,
                    StudyRoomModel.capacity: room.capacity,
                    StudyRoomModel.member_count: room.active_member_count,
                    StudyRoomModel.status: room.status,
                    StudyRoomModel.archived_at: room.archived_at,
                    StudyRoomModel.deleted_at: room.deleted_at,
                    StudyRoomModel.deleted_by: room.deleted_by,
                    StudyRoomModel.configuration_version: room.configuration_version,
                }
            )
        )
        await session.execute(statement)

        configuration_event = self._configuration_event(room)
        if configuration_event is not None:
            history_statement = pg_insert(StudyRoomConfigurationHistoryModel).values(
                {
                    StudyRoomConfigurationHistoryModel.room_id: room.room_id,
                    StudyRoomConfigurationHistoryModel.revision: room.configuration_version,
                    StudyRoomConfigurationHistoryModel.name: room.name,
                    StudyRoomConfigurationHistoryModel.image: room.image,
                    StudyRoomConfigurationHistoryModel.description: room.description,
                    StudyRoomConfigurationHistoryModel.visibility: room.visibility,
                    StudyRoomConfigurationHistoryModel.join_policy: room.join_policy,
                    StudyRoomConfigurationHistoryModel.capacity: room.capacity,
                    StudyRoomConfigurationHistoryModel.changed_by: room.owner_id,
                    StudyRoomConfigurationHistoryModel.changed_at: configuration_event.occurred_at,
                }
            )
            history_statement = history_statement.on_conflict_do_nothing(
                index_elements=[
                    StudyRoomConfigurationHistoryModel.room_id,
                    StudyRoomConfigurationHistoryModel.revision,
                ]
            )
            await session.execute(history_statement)

        if room.memberships:
            membership_statement = pg_insert(RoomMembershipModel).values(
                [
                    {
                        RoomMembershipModel.room_id: room.room_id,
                        RoomMembershipModel.user_id: membership.user_id,
                        RoomMembershipModel.joined_at: membership.joined_at,
                        RoomMembershipModel.role: membership.role,
                        RoomMembershipModel.status: membership.status,
                        RoomMembershipModel.left_at: membership.left_at,
                    }
                    for membership in room.memberships
                ]
            )
            membership_statement = membership_statement.on_conflict_do_update(
                index_elements=[
                    RoomMembershipModel.room_id,
                    RoomMembershipModel.user_id,
                    RoomMembershipModel.joined_at,
                ],
                set_={
                    RoomMembershipModel.role: membership_statement.excluded.role,
                    RoomMembershipModel.status: membership_statement.excluded.status,
                    RoomMembershipModel.left_at: membership_statement.excluded.left_at,
                },
            )
            await session.execute(membership_statement)

        if room.join_requests:
            request_statement = pg_insert(RoomJoinRequestModel).values(
                [
                    {
                        RoomJoinRequestModel.id: request.request_id,
                        RoomJoinRequestModel.room_id: room.room_id,
                        RoomJoinRequestModel.user_id: request.user_id,
                        RoomJoinRequestModel.requested_at: request.requested_at,
                        RoomJoinRequestModel.status: request.status,
                        RoomJoinRequestModel.decided_at: request.decided_at,
                        RoomJoinRequestModel.decided_by: request.decided_by,
                    }
                    for request in room.join_requests
                ]
            )
            request_statement = request_statement.on_conflict_do_update(
                index_elements=[RoomJoinRequestModel.id],
                set_={
                    RoomJoinRequestModel.status: request_statement.excluded.status,
                    RoomJoinRequestModel.decided_at: request_statement.excluded.decided_at,
                    RoomJoinRequestModel.decided_by: request_statement.excluded.decided_by,
                },
            )
            await session.execute(request_statement)

    async def _hydrate(
        self,
        session: AsyncSession,
        model: StudyRoomModel,
        *,
        membership_user_ids: tuple[domain.UserId, ...],
        pending_request_id: domain.JoinRequestId | None,
        pending_request_user_id: domain.UserId | None,
    ) -> domain.StudyRoom:
        """
        -- If request_filters:
        SELECT id, room_id, user_id, requested_at, status, decided_at, decided_by
        FROM study_room_join_requests
        WHERE room_id = :room_id
          AND status = 'PENDING'
          AND (id = :pending_request_id OR user_id = :pending_request_user_id)
        ORDER BY requested_at;

        SELECT room_id, user_id, joined_at, role, status, left_at
        FROM study_room_memberships
        WHERE room_id = :room_id
          AND user_id IN (:user_ids...)
          AND status = 'ACTIVE';
        """
        requested_members = set(membership_user_ids)
        requested_members.add(domain.UserId(model.owner_id))
        request_filters: list[ColumnElement[bool]] = []
        if pending_request_id is not None:
            request_filters.append(RoomJoinRequestModel.id == pending_request_id)
        if pending_request_user_id is not None:
            request_filters.append(
                RoomJoinRequestModel.user_id == pending_request_user_id
            )

        requests: tuple[RoomJoinRequestModel, ...] = ()
        if request_filters:
            requests_statement = (
                sa.select(RoomJoinRequestModel)
                .where(
                    RoomJoinRequestModel.room_id == model.id,
                    RoomJoinRequestModel.status == domain.JoinRequestStatus.PENDING,
                    sa.or_(*request_filters),
                )
                .order_by(RoomJoinRequestModel.requested_at)
            )
            requests = tuple((await session.scalars(requests_statement)).all())
            requested_members.update(
                domain.UserId(request.user_id) for request in requests
            )

        membership_statement = sa.select(RoomMembershipModel).where(
            RoomMembershipModel.room_id == model.id,
            RoomMembershipModel.user_id.in_(requested_members),
            RoomMembershipModel.status == domain.MembershipStatus.ACTIVE,
        )
        memberships = (await session.scalars(membership_statement)).all()

        return domain.StudyRoom.rehydrate(
            room_id=domain.RoomId(model.id),
            owner_id=domain.UserId(model.owner_id),
            name=model.name,
            image=model.image,
            description=model.description,
            visibility=model.visibility,
            join_policy=model.join_policy,
            capacity=model.capacity,
            invitation_code=model.invitation_code,
            created_at=model.created_at,
            status=model.status,
            archived_at=model.archived_at,
            deleted_at=model.deleted_at,
            deleted_by=domain.UserId(model.deleted_by) if model.deleted_by else None,
            configuration_version=model.configuration_version,
            active_member_count=model.member_count,
            memberships=tuple(
                domain.RoomMembership(
                    user_id=domain.UserId(item.user_id),
                    role=item.role,
                    joined_at=item.joined_at,
                    status=item.status,
                    left_at=item.left_at,
                )
                for item in memberships
            ),
            join_requests=tuple(
                domain.RoomJoinRequest(
                    request_id=domain.JoinRequestId(item.id),
                    user_id=domain.UserId(item.user_id),
                    requested_at=item.requested_at,
                    status=item.status,
                    decided_at=item.decided_at,
                    decided_by=domain.UserId(item.decided_by)
                    if item.decided_by
                    else None,
                )
                for item in requests
            ),
        )

    @staticmethod
    def _configuration_event(
        room: domain.StudyRoom,
    ) -> domain.StudyRoomConfigurationUpdated | None:
        return next(
            (
                item
                for item in reversed(room.events)
                if isinstance(item, domain.StudyRoomConfigurationUpdated)
            ),
            None,
        )


class StudySessionRepo:
    async def add(
        self, session: AsyncSession, study_session: domain.StudySession
    ) -> None:
        """
        INSERT INTO study_sessions_v2 (
            id, room_id, user_id, catalog_id, plan_block_id,
            started_at, mode, planned_duration_minutes, status,
            completed_at, staled_at
        ) VALUES (
            :id, :room_id, :user_id, :catalog_id, :plan_block_id,
            :started_at, :mode, :planned_duration_minutes, :status,
            :completed_at, :staled_at
        );
        """
        await session.execute(
            sa.insert(StudySessionModel).values(
                {
                    StudySessionModel.id: study_session.session_id,
                    StudySessionModel.room_id: study_session.room_id,
                    StudySessionModel.user_id: study_session.user_id,
                    StudySessionModel.catalog_id: study_session.catalog_id,
                    StudySessionModel.plan_block_id: study_session.plan_block_id,
                    StudySessionModel.started_at: study_session.started_at,
                    StudySessionModel.mode: study_session.mode,
                    StudySessionModel.planned_duration_minutes: (
                        study_session.planned_duration_minutes
                    ),
                    StudySessionModel.status: study_session.status,
                    StudySessionModel.completed_at: study_session.completed_at,
                    StudySessionModel.staled_at: study_session.staled_at,
                }
            )
        )

    async def get_by_id(
        self,
        session: AsyncSession,
        session_id: domain.SessionId,
        *,
        db_lock: DBLock | None = None,
    ) -> domain.StudySession | None:
        """
        -- Optional lock:
        SELECT set_config('lock_timeout', :lock_timeout, true);

        SELECT
            id, room_id, user_id, catalog_id, plan_block_id,
            started_at, mode, planned_duration_minutes, status,
            completed_at, staled_at
        FROM study_sessions_v2
        WHERE id = :session_id
        FOR UPDATE [SKIP LOCKED];
        """
        statement = sa.select(StudySessionModel).where(
            StudySessionModel.id == session_id
        )
        if db_lock is not None and db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout", f"{db_lock.timeout_second}s", True
                    )
                )
            )
            statement = statement.with_for_update(skip_locked=db_lock.skip_locked)

        model = await session.scalar(statement)
        return self._domain(model) if model else None

    async def get_active_for_user(
        self,
        session: AsyncSession,
        user_id: domain.UserId,
    ) -> domain.StudySession | None:
        """
        SELECT
            id, room_id, user_id, catalog_id, plan_block_id,
            started_at, mode, planned_duration_minutes, status,
            completed_at, staled_at
        FROM study_sessions_v2
        WHERE user_id = :user_id
          AND status = 'ACTIVE';
        """
        statement = sa.select(StudySessionModel).where(
            StudySessionModel.user_id == user_id,
            StudySessionModel.status == domain.StudySessionStatus.ACTIVE,
        )
        model = await session.scalar(statement)
        return self._domain(model) if model else None

    async def completed_seconds_by_planned_blocks(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        plan_block_ids: tuple[domain.PlanBlockId, ...],
    ) -> dict[domain.PlanBlockId, int]:
        """
        SELECT
            plan_block_id,
            CAST(FLOOR(COALESCE(SUM(EXTRACT(epoch FROM completed_at - started_at)), 0)) AS BIGINT)
        FROM study_sessions_v2
        WHERE user_id = :user_id
          AND plan_block_id IN (:plan_block_ids...)
          AND status = 'COMPLETED'
        GROUP BY plan_block_id;
        """
        if not plan_block_ids:
            return {}
        elapsed_seconds = sa.extract(
            "epoch", StudySessionModel.completed_at - StudySessionModel.started_at
        )
        rows = (
            (
                await session.execute(
                    sa.select(
                        StudySessionModel.plan_block_id,
                        sa.cast(
                            sa.func.floor(
                                sa.func.coalesce(sa.func.sum(elapsed_seconds), 0)
                            ),
                            sa.BigInteger,
                        ),
                    )
                    .where(
                        StudySessionModel.user_id == user_id,
                        StudySessionModel.plan_block_id.in_(plan_block_ids),
                        StudySessionModel.status == domain.StudySessionStatus.COMPLETED,
                    )
                    .group_by(StudySessionModel.plan_block_id)
                )
            )
            .tuples()
            .all()
        )
        result: dict[domain.PlanBlockId, int] = {}
        for block_id, seconds in rows:
            if block_id is not None:
                result[domain.PlanBlockId(block_id)] = int(seconds)
        return result

    async def update(
        self, session: AsyncSession, study_session: domain.StudySession
    ) -> None:
        """
        UPDATE study_sessions_v2
        SET status = :status,
            completed_at = :completed_at,
            staled_at = :staled_at
        WHERE id = :session_id;
        """
        statement = (
            sa.update(StudySessionModel)
            .where(StudySessionModel.id == study_session.session_id)
            .values(
                {
                    StudySessionModel.status: study_session.status,
                    StudySessionModel.completed_at: study_session.completed_at,
                    StudySessionModel.staled_at: study_session.staled_at,
                }
            )
        )
        await session.execute(statement)

    async def mark_stale_if_active(
        self, session: AsyncSession, study_session: domain.StudySession
    ) -> bool:
        """
        UPDATE study_sessions_v2
        SET status = :status,
            staled_at = :staled_at
        WHERE id = :session_id
          AND status = 'ACTIVE'
        RETURNING id;
        """
        statement = (
            sa.update(StudySessionModel)
            .where(
                StudySessionModel.id == study_session.session_id,
                StudySessionModel.status == domain.StudySessionStatus.ACTIVE,
            )
            .values(
                {
                    StudySessionModel.status: study_session.status,
                    StudySessionModel.staled_at: study_session.staled_at,
                }
            )
            .returning(StudySessionModel.id)
        )
        return await session.scalar(statement) is not None

    @staticmethod
    def _domain(model: StudySessionModel) -> domain.StudySession:
        return domain.StudySession.rehydrate(
            session_id=domain.SessionId(model.id),
            room_id=domain.RoomId(model.room_id),
            user_id=domain.UserId(model.user_id),
            catalog_id=(
                domain.CatalogId(model.catalog_id)
                if model.catalog_id is not None
                else None
            ),
            plan_block_id=(
                domain.PlanBlockId(model.plan_block_id)
                if model.plan_block_id is not None
                else None
            ),
            started_at=model.started_at,
            mode=model.mode,
            planned_duration_minutes=model.planned_duration_minutes,
            status=model.status,
            completed_at=model.completed_at,
            staled_at=model.staled_at,
        )


class StudyReflectionRepo:
    async def add(
        self, session: AsyncSession, reflection: domain.SessionReflection
    ) -> None:
        """
        INSERT INTO study_session_reflections (
            id, session_id, user_id, lesson_key, lesson_context,
            custom_lesson, question_key, answer_key, created_at,
            answered_at
        ) VALUES (
            :id, :session_id, :user_id, :lesson_key, :lesson_context,
            :custom_lesson, :question_key, :answer_key, :created_at,
            :answered_at
        );

        -- If reflection.subject_keys:
        INSERT INTO study_session_reflection_subjects (
            reflection_id, subject_key
        ) VALUES (
            :reflection_id, :subject_key
        );
        """
        await session.execute(
            sa.insert(StudySessionReflectionModel).values(
                {
                    StudySessionReflectionModel.id: reflection.reflection_id,
                    StudySessionReflectionModel.session_id: reflection.session_id,
                    StudySessionReflectionModel.user_id: reflection.user_id,
                    StudySessionReflectionModel.lesson_key: reflection.lesson_key.value,
                    StudySessionReflectionModel.lesson_context: reflection.lesson_context,
                    StudySessionReflectionModel.custom_lesson: reflection.custom_lesson,
                    StudySessionReflectionModel.question_key: reflection.question_key.value,
                    StudySessionReflectionModel.answer_key: reflection.answer_key,
                    StudySessionReflectionModel.created_at: reflection.created_at,
                    StudySessionReflectionModel.answered_at: reflection.answered_at,
                }
            )
        )
        if reflection.subject_keys:
            await session.execute(
                sa.insert(StudySessionReflectionSubjectModel).values(
                    [
                        {
                            StudySessionReflectionSubjectModel.reflection_id: reflection.reflection_id,
                            StudySessionReflectionSubjectModel.subject_key: subject.value,
                        }
                        for subject in reflection.subject_keys
                    ]
                )
            )

    async def get_by_id(
        self,
        session: AsyncSession,
        reflection_id: domain.ReflectionId,
        *,
        db_lock: DBLock | None = None,
    ) -> domain.SessionReflection | None:
        """
        -- Optional lock:
        SELECT set_config('lock_timeout', :lock_timeout, true);

        SELECT
            id, session_id, user_id, lesson_key, lesson_context,
            custom_lesson, question_key, answer_key, created_at,
            answered_at
        FROM study_session_reflections
        WHERE id = :reflection_id
        FOR UPDATE [SKIP LOCKED];
        """
        statement = sa.select(StudySessionReflectionModel).where(
            StudySessionReflectionModel.id == reflection_id
        )
        if db_lock is not None and db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout", f"{db_lock.timeout_second}s", True
                    )
                )
            )
            statement = statement.with_for_update(skip_locked=db_lock.skip_locked)
        model = await session.scalar(statement)
        return await self._domain(session, model) if model is not None else None

    async def get_by_session_id(
        self,
        session: AsyncSession,
        session_id: domain.SessionId,
    ) -> domain.SessionReflection | None:
        """
        SELECT
            id, session_id, user_id, lesson_key, lesson_context,
            custom_lesson, question_key, answer_key, created_at,
            answered_at
        FROM study_session_reflections
        WHERE session_id = :session_id;
        """
        model = await session.scalar(
            sa.select(StudySessionReflectionModel).where(
                StudySessionReflectionModel.session_id == session_id
            )
        )
        return await self._domain(session, model) if model is not None else None

    async def question_counts(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        lesson_context: str,
    ) -> dict[domain.ReflectionQuestionKey, int]:
        """
        SELECT question_key, COUNT(id)
        FROM study_session_reflections
        WHERE user_id = :user_id
          AND lesson_context = :lesson_context
        GROUP BY question_key;
        """
        statement = (
            sa.select(
                StudySessionReflectionModel.question_key,
                sa.func.count(StudySessionReflectionModel.id),
            )
            .where(
                StudySessionReflectionModel.user_id == user_id,
                StudySessionReflectionModel.lesson_context == lesson_context,
            )
            .group_by(StudySessionReflectionModel.question_key)
        )
        rows = (await session.execute(statement)).tuples().all()
        return {
            domain.ReflectionQuestionKey(question_key): count
            for question_key, count in rows
        }

    async def update(
        self, session: AsyncSession, reflection: domain.SessionReflection
    ) -> None:
        """
        UPDATE study_session_reflections
        SET answer_key = :answer_key,
            answered_at = :answered_at
        WHERE id = :reflection_id;
        """
        await session.execute(
            sa.update(StudySessionReflectionModel)
            .where(StudySessionReflectionModel.id == reflection.reflection_id)
            .values(
                {
                    StudySessionReflectionModel.answer_key: reflection.answer_key,
                    StudySessionReflectionModel.answered_at: reflection.answered_at,
                }
            )
        )

    @staticmethod
    async def _domain(
        session: AsyncSession, model: StudySessionReflectionModel
    ) -> domain.SessionReflection:
        """
        SELECT subject_key
        FROM study_session_reflection_subjects
        WHERE reflection_id = :reflection_id;
        """
        subject_keys = (
            await session.scalars(
                sa.select(StudySessionReflectionSubjectModel.subject_key).where(
                    StudySessionReflectionSubjectModel.reflection_id == model.id
                )
            )
        ).all()
        return domain.SessionReflection.rehydrate(
            reflection_id=domain.ReflectionId(model.id),
            session_id=domain.SessionId(model.session_id),
            user_id=domain.UserId(model.user_id),
            lesson_key=domain.LessonKey(model.lesson_key),
            subject_keys=frozenset(domain.SubjectKey(item) for item in subject_keys),
            custom_lesson=model.custom_lesson,
            question_key=domain.ReflectionQuestionKey(model.question_key),
            answer_key=model.answer_key,
            created_at=model.created_at,
            answered_at=model.answered_at,
        )


class StudyReadRepo:
    async def room_names(
        self,
        session: AsyncSession,
        *,
        room_ids: tuple[domain.RoomId, ...],
    ) -> list[RoomNameProjection]:
        """
        SELECT id, name
        FROM study_rooms
        WHERE id IN (:room_ids...)
          AND status != 'SOFT_DELETED';
        """
        statement = sa.select(StudyRoomModel.id, StudyRoomModel.name).where(
            StudyRoomModel.id.in_(room_ids),
            StudyRoomModel.status != domain.RoomStatus.SOFT_DELETED,
        )
        rows = (await session.execute(statement)).tuples().all()
        return [
            RoomNameProjection(room_id=domain.RoomId(room_id), name=name)
            for room_id, name in rows
        ]

    async def active_room_session_summary(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        max_open_session_minutes: int,
        timer_grace_minutes: int,
    ) -> ActiveRoomSessionSummaryProjection | None:
        """
        WITH active_room AS (
            SELECT id AS room_id
            FROM study_rooms
            WHERE id = :room_id
              AND status = 'ACTIVE'
        ),
        active_room_sessions AS (
            SELECT
                study_sessions_v2.user_id AS user_id,
                study_sessions_v2.started_at AS started_at
            FROM study_sessions_v2
            JOIN study_room_memberships
              ON study_room_memberships.room_id = study_sessions_v2.room_id
             AND study_room_memberships.user_id = study_sessions_v2.user_id
             AND study_room_memberships.status = 'ACTIVE'
            JOIN active_room
              ON active_room.room_id = study_sessions_v2.room_id
            WHERE study_sessions_v2.status = 'ACTIVE'
              AND CURRENT_TIMESTAMP < CASE
                  WHEN study_sessions_v2.mode = 'TIMER'
                  THEN study_sessions_v2.started_at
                       + (study_sessions_v2.planned_duration_minutes + :timer_grace_minutes) * INTERVAL '1 minute'
                  ELSE study_sessions_v2.started_at
                       + :max_open_session_minutes * INTERVAL '1 minute'
              END
        )
        SELECT
            (SELECT COUNT(*) FROM active_room_sessions) AS active_members,
            active_room_sessions.user_id,
            CAST(FLOOR(EXTRACT(epoch FROM CURRENT_TIMESTAMP - active_room_sessions.started_at) / 60) AS BIGINT) AS session_time_min
        FROM active_room
        LEFT OUTER JOIN active_room_sessions ON true
        ORDER BY active_room_sessions.started_at, active_room_sessions.user_id
        LIMIT 5;
        """
        active_room = (
            sa.select(StudyRoomModel.id.label("room_id"))
            .where(
                StudyRoomModel.id == room_id,
                StudyRoomModel.status == domain.RoomStatus.ACTIVE,
            )
            .cte("active_room")
        )
        active_sessions = (
            sa.select(
                StudySessionModel.user_id.label("user_id"),
                StudySessionModel.started_at.label("started_at"),
            )
            .select_from(StudySessionModel)
            .join(
                RoomMembershipModel,
                sa.and_(
                    RoomMembershipModel.room_id == StudySessionModel.room_id,
                    RoomMembershipModel.user_id == StudySessionModel.user_id,
                    RoomMembershipModel.status == domain.MembershipStatus.ACTIVE,
                ),
            )
            .join(
                active_room,
                active_room.c.room_id == StudySessionModel.room_id,
            )
            .where(
                _fresh_active_session_condition(
                    max_open_session_minutes=max_open_session_minutes,
                    timer_grace_minutes=timer_grace_minutes,
                )
            )
            .cte("active_room_sessions")
        )
        elapsed_minutes = sa.cast(
            sa.func.floor(
                sa.extract(
                    "epoch", sa.func.current_timestamp() - active_sessions.c.started_at
                )
                / 60
            ),
            sa.BigInteger,
        ).label("session_time_min")
        active_member_count = (
            sa.select(sa.func.count())
            .select_from(active_sessions)
            .scalar_subquery()
            .label("active_members")
        )
        statement = (
            sa.select(
                active_member_count,
                active_sessions.c.user_id,
                elapsed_minutes,
            )
            .select_from(active_room)
            .outerjoin(active_sessions, sa.true())
            .order_by(active_sessions.c.started_at, active_sessions.c.user_id)
            .limit(5)
        )
        rows = cast(
            list[tuple[int, domain.UserId | None, int | None]],
            (await session.execute(statement)).tuples().all(),
        )
        if not rows:
            return None
        active_members, _, _ = rows[0]
        longest_sessions: list[LongestActiveSessionProjection] = []
        for _, user_id, duration in rows:
            if user_id is not None and duration is not None:
                longest_sessions.append(
                    LongestActiveSessionProjection(
                        user_id=domain.UserId(user_id),
                        session_time_min=int(duration),
                    )
                )
        return ActiveRoomSessionSummaryProjection(
            active_members=int(active_members),
            longest_sessions=tuple(longest_sessions),
        )

    async def room_detail(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        user_id: domain.UserId | None,
    ) -> RoomDetailProjection | None:
        """
        SELECT
            study_rooms.id,
            study_rooms.name,
            study_rooms.image,
            study_rooms.description,
            study_rooms.visibility,
            study_rooms.join_policy,
            study_rooms.capacity,
            study_rooms.invitation_code,
            study_rooms.status,
            (
                SELECT study_room_memberships.role
                FROM study_room_memberships
                WHERE study_room_memberships.room_id = study_rooms.id
                  AND study_room_memberships.user_id = :user_id
                  AND study_room_memberships.status = 'ACTIVE'
                LIMIT 1
            ) AS membership_role,
            EXISTS (
                SELECT 1
                FROM study_room_join_requests
                WHERE study_room_join_requests.room_id = study_rooms.id
                  AND study_room_join_requests.user_id = :user_id
                  AND study_room_join_requests.status = 'PENDING'
            ) AS pending_request_for_user,
            study_rooms.member_count,
            CASE
                WHEN study_rooms.join_policy = 'APPROVAL_REQUIRED'
                 AND (membership_role IN ('OWNER', 'ADMIN'))
                THEN (
                    SELECT COUNT(*)
                    FROM study_room_join_requests
                    WHERE study_room_join_requests.room_id = study_rooms.id
                      AND study_room_join_requests.status = 'PENDING'
                )
                ELSE NULL
            END AS visible_pending_count
        FROM study_rooms
        WHERE study_rooms.id = :room_id;
        """
        membership_role: ColumnElement[domain.MembershipRole | None]
        if user_id is None:
            membership_role = cast(
                ColumnElement[domain.MembershipRole | None],
                sa.literal(None, type_=sa.Enum(domain.MembershipRole)),
            )
        else:
            membership_role = cast(
                ColumnElement[domain.MembershipRole | None],
                sa.select(RoomMembershipModel.role)
                .where(
                    RoomMembershipModel.room_id == StudyRoomModel.id,
                    RoomMembershipModel.user_id == user_id,
                    RoomMembershipModel.status == domain.MembershipStatus.ACTIVE,
                )
                .limit(1)
                .scalar_subquery(),
            )

        pending_count = (
            sa.select(sa.func.count())
            .where(
                RoomJoinRequestModel.room_id == StudyRoomModel.id,
                RoomJoinRequestModel.status == domain.JoinRequestStatus.PENDING,
            )
            .correlate(StudyRoomModel)
            .scalar_subquery()
        )
        pending_request_for_user: ColumnElement[bool | None]
        if user_id is None:
            pending_request_for_user = cast(
                ColumnElement[bool | None], sa.literal(None, type_=sa.Boolean())
            )
        else:
            pending_request_for_user = cast(
                ColumnElement[bool | None],
                sa.exists().where(
                    RoomJoinRequestModel.room_id == StudyRoomModel.id,
                    RoomJoinRequestModel.user_id == user_id,
                    RoomJoinRequestModel.status == domain.JoinRequestStatus.PENDING,
                ),
            )
        moderator = membership_role.in_(
            (domain.MembershipRole.OWNER, domain.MembershipRole.ADMIN)
        )
        visible_pending_count = sa.case(
            (
                sa.and_(
                    StudyRoomModel.join_policy
                    == domain.RoomJoinPolicy.APPROVAL_REQUIRED,
                    moderator,
                ),
                pending_count,
            ),
            else_=sa.null(),
        )
        statement = sa.select(
            StudyRoomModel.id,
            StudyRoomModel.name,
            StudyRoomModel.image,
            StudyRoomModel.description,
            StudyRoomModel.visibility,
            StudyRoomModel.join_policy,
            StudyRoomModel.capacity,
            StudyRoomModel.invitation_code,
            StudyRoomModel.status,
            membership_role,
            pending_request_for_user,
            StudyRoomModel.member_count,
            visible_pending_count,
        ).where(StudyRoomModel.id == room_id)
        row = (await session.execute(statement)).tuples().one_or_none()
        if row is None:
            return None
        (
            selected_room_id,
            name,
            image,
            description,
            visibility,
            join_policy,
            capacity,
            invitation_code,
            status,
            role,
            selected_has_pending_join_request,
            selected_member_count,
            selected_pending_count,
        ) = row
        return RoomDetailProjection(
            room_id=domain.RoomId(selected_room_id),
            name=name,
            image=image,
            description=description,
            visibility=visibility,
            join_policy=join_policy,
            capacity=capacity,
            invitation_code=invitation_code,
            status=status,
            role=role,
            has_pending_join_request=selected_has_pending_join_request,
            member_count=selected_member_count,
            pending_join_request_count=selected_pending_count,
        )

    async def invitation_room_id(
        self,
        session: AsyncSession,
        *,
        invitation_code: str,
    ) -> domain.RoomId | None:
        """
        SELECT id
        FROM study_rooms
        WHERE invitation_code = :invitation_code
          AND status = 'ACTIVE';
        """
        statement = sa.select(StudyRoomModel.id).where(
            StudyRoomModel.invitation_code == invitation_code,
            StudyRoomModel.status == domain.RoomStatus.ACTIVE,
        )

        room_id = await session.scalar(statement)
        return room_id

    async def caller_room_states(
        self,
        session: AsyncSession,
        *,
        room_ids: tuple[domain.RoomId, ...],
        user_id: domain.UserId,
    ) -> list[CallerRoomStateProjection]:
        """
        SELECT
            study_rooms.id,
            EXISTS (
                SELECT 1
                FROM study_room_memberships
                WHERE study_room_memberships.room_id = study_rooms.id
                  AND study_room_memberships.user_id = :user_id
                  AND study_room_memberships.status = 'ACTIVE'
            ) AS active_membership,
            EXISTS (
                SELECT 1
                FROM study_room_join_requests
                WHERE study_room_join_requests.room_id = study_rooms.id
                  AND study_room_join_requests.user_id = :user_id
                  AND study_room_join_requests.status = 'PENDING'
            ) AS pending_request
        FROM study_rooms
        WHERE study_rooms.id IN (:room_ids...);
        """
        active_membership = sa.exists().where(
            RoomMembershipModel.room_id == StudyRoomModel.id,
            RoomMembershipModel.user_id == user_id,
            RoomMembershipModel.status == domain.MembershipStatus.ACTIVE,
        )
        pending_request = sa.exists().where(
            RoomJoinRequestModel.room_id == StudyRoomModel.id,
            RoomJoinRequestModel.user_id == user_id,
            RoomJoinRequestModel.status == domain.JoinRequestStatus.PENDING,
        )
        statement = sa.select(
            StudyRoomModel.id,
            active_membership,
            pending_request,
        ).where(StudyRoomModel.id.in_(room_ids))
        rows = (await session.execute(statement)).tuples().all()
        return [
            CallerRoomStateProjection(
                room_id=domain.RoomId(room_id),
                is_member=is_member,
                has_pending_request=has_pending_request,
            )
            for room_id, is_member, has_pending_request in rows
        ]

    @staticmethod
    def _room_scope_conditions(
        *,
        text: str,
        join_policy: domain.RoomJoinPolicy | None,
        user_id: domain.UserId | None,
        exact_room_id: domain.RoomId | None,
    ) -> tuple[ColumnElement[bool], ...]:
        """
        -- Scope conditions applied to study_rooms:
        -- If exact_room_id:
        --   study_rooms.id = :exact_room_id AND study_rooms.status = 'ACTIVE'
        -- Else if user_id:
        --   study_rooms.status != 'SOFT_DELETED'
        --   AND EXISTS (
        --       SELECT 1 FROM study_room_memberships
        --       WHERE study_room_memberships.room_id = study_rooms.id
        --         AND study_room_memberships.user_id = :user_id
        --         AND study_room_memberships.status = 'ACTIVE'
        --   )
        -- Else:
        --   study_rooms.status = 'ACTIVE' AND study_rooms.visibility = 'VISIBLE'
        -- Optional text filter: study_rooms.name ILIKE :pattern
        -- Optional join_policy filter: study_rooms.join_policy = :join_policy
        """
        conditions: list[ColumnElement[bool]] = []
        if exact_room_id is not None:
            conditions.extend(
                (
                    StudyRoomModel.id == exact_room_id,
                    StudyRoomModel.status == domain.RoomStatus.ACTIVE,
                )
            )
        elif user_id is not None:
            conditions.extend(
                (
                    StudyRoomModel.status != domain.RoomStatus.SOFT_DELETED,
                    sa.exists(
                        sa.select(1).where(
                            RoomMembershipModel.room_id == StudyRoomModel.id,
                            RoomMembershipModel.user_id == user_id,
                            RoomMembershipModel.status
                            == domain.MembershipStatus.ACTIVE,
                        )
                    ),
                )
            )
        else:
            conditions.extend(
                (
                    StudyRoomModel.status == domain.RoomStatus.ACTIVE,
                    StudyRoomModel.visibility == domain.RoomVisibility.VISIBLE,
                )
            )
        if text:
            conditions.append(StudyRoomModel.name.ilike(f"%{text}%"))
        if join_policy is not None:
            conditions.append(StudyRoomModel.join_policy == join_policy)
        return tuple(conditions)

    async def newest_rooms(
        self,
        session: AsyncSession,
        *,
        text: str,
        join_policy: domain.RoomJoinPolicy | None,
        user_id: domain.UserId | None,
        exact_room_id: domain.RoomId | None,
        cursor: tuple[datetime, domain.RoomId] | None,
        limit: int,
    ) -> list[NewestRoomProjection]:
        """
        SELECT
            id, name, image, visibility, join_policy, created_at
        FROM study_rooms
        WHERE [scope_conditions...]
          [AND (created_at < :cursor_created_at OR (created_at = :cursor_created_at AND id < :cursor_id))]
        ORDER BY created_at DESC, id DESC
        LIMIT :limit + 1;
        """
        statement = sa.select(
            StudyRoomModel.id,
            StudyRoomModel.name,
            StudyRoomModel.image,
            StudyRoomModel.visibility,
            StudyRoomModel.join_policy,
            StudyRoomModel.created_at,
        ).where(
            *self._room_scope_conditions(
                text=text,
                join_policy=join_policy,
                user_id=user_id,
                exact_room_id=exact_room_id,
            )
        )
        if cursor is not None:
            cursor_created_at, cursor_id = cursor
            statement = statement.where(
                sa.or_(
                    StudyRoomModel.created_at < cursor_created_at,
                    sa.and_(
                        StudyRoomModel.created_at == cursor_created_at,
                        StudyRoomModel.id < cursor_id,
                    ),
                )
            )

        statement = statement.order_by(
            StudyRoomModel.created_at.desc(), StudyRoomModel.id.desc()
        ).limit(limit + 1)
        rows = (await session.execute(statement)).tuples().all()
        return [
            NewestRoomProjection(
                id=domain.RoomId(room_id),
                name=name,
                image=image,
                visibility=visibility,
                join_policy=join_policy_value,
                created_at=created_at,
            )
            for room_id, name, image, visibility, join_policy_value, created_at in rows
        ]

    async def room_count(
        self,
        session: AsyncSession,
        *,
        text: str,
        join_policy: domain.RoomJoinPolicy | None,
        user_id: domain.UserId | None,
        exact_room_id: domain.RoomId | None,
    ) -> int:
        """
        SELECT COUNT(id)
        FROM study_rooms
        WHERE [scope_conditions...];
        """
        statement = sa.select(sa.func.count(StudyRoomModel.id)).where(
            *self._room_scope_conditions(
                text=text,
                join_policy=join_policy,
                user_id=user_id,
                exact_room_id=exact_room_id,
            )
        )
        return int(await session.scalar(statement) or 0)

    async def rooms_by_member_count(
        self,
        session: AsyncSession,
        *,
        text: str,
        join_policy: domain.RoomJoinPolicy | None,
        user_id: domain.UserId | None,
        exact_room_id: domain.RoomId | None,
        cursor: tuple[int, datetime, domain.RoomId] | None,
        limit: int,
    ) -> list[MemberCountRoomProjection]:
        """
        SELECT
            id, name, image, visibility, join_policy,
            created_at, capacity, member_count
        FROM study_rooms
        WHERE [scope_conditions...]
          [AND (
              member_count < :cursor_count
              OR (member_count = :cursor_count AND (
                  created_at < :cursor_created_at
                  OR (created_at = :cursor_created_at AND id < :cursor_id)
              ))
          )]
        ORDER BY member_count DESC, created_at DESC, id DESC
        LIMIT :limit + 1;
        """
        member_count = StudyRoomModel.member_count
        statement = sa.select(
            StudyRoomModel.id,
            StudyRoomModel.name,
            StudyRoomModel.image,
            StudyRoomModel.visibility,
            StudyRoomModel.join_policy,
            StudyRoomModel.created_at,
            StudyRoomModel.capacity,
            member_count,
        ).where(
            *self._room_scope_conditions(
                text=text,
                join_policy=join_policy,
                user_id=user_id,
                exact_room_id=exact_room_id,
            )
        )
        if cursor is not None:
            cursor_count, cursor_created_at, cursor_id = cursor
            statement = statement.where(
                sa.or_(
                    member_count < cursor_count,
                    sa.and_(
                        member_count == cursor_count,
                        sa.or_(
                            StudyRoomModel.created_at < cursor_created_at,
                            sa.and_(
                                StudyRoomModel.created_at == cursor_created_at,
                                StudyRoomModel.id < cursor_id,
                            ),
                        ),
                    ),
                )
            )
        statement = statement.order_by(
            member_count.desc(),
            StudyRoomModel.created_at.desc(),
            StudyRoomModel.id.desc(),
        ).limit(limit + 1)
        rows = (await session.execute(statement)).tuples().all()
        return [
            MemberCountRoomProjection(
                id=domain.RoomId(room_id),
                name=name,
                image=image,
                visibility=visibility,
                join_policy=join_policy_value,
                created_at=created_at,
                capacity=capacity,
                member_count=member_count_value,
            )
            for (
                room_id,
                name,
                image,
                visibility,
                join_policy_value,
                created_at,
                capacity,
                member_count_value,
            ) in rows
        ]

    async def rooms_by_online_member_count(
        self,
        session: AsyncSession,
        *,
        text: str,
        join_policy: domain.RoomJoinPolicy | None,
        user_id: domain.UserId | None,
        exact_room_id: domain.RoomId | None,
        cursor: tuple[int, datetime, domain.RoomId] | None,
        limit: int,
        max_open_session_minutes: int,
        timer_grace_minutes: int,
    ) -> list[OnlineMemberCountRoomProjection]:
        """
        SELECT
            study_rooms.id,
            study_rooms.name,
            study_rooms.image,
            study_rooms.visibility,
            study_rooms.join_policy,
            study_rooms.created_at,
            (
                SELECT COUNT(DISTINCT study_sessions_v2.user_id)
                FROM study_sessions_v2
                JOIN study_room_memberships
                  ON study_room_memberships.room_id = study_sessions_v2.room_id
                 AND study_room_memberships.user_id = study_sessions_v2.user_id
                 AND study_room_memberships.status = 'ACTIVE'
                WHERE study_sessions_v2.room_id = study_rooms.id
                  AND study_sessions_v2.status = 'ACTIVE'
                  AND CURRENT_TIMESTAMP < CASE
                      WHEN study_sessions_v2.mode = 'TIMER'
                      THEN study_sessions_v2.started_at
                           + (study_sessions_v2.planned_duration_minutes + :timer_grace_minutes) * INTERVAL '1 minute'
                      ELSE study_sessions_v2.started_at
                           + :max_open_session_minutes * INTERVAL '1 minute'
                  END
            ) AS online_member_count
        FROM study_rooms
        WHERE [scope_conditions...]
          [AND (
              online_member_count < :cursor_count
              OR (online_member_count = :cursor_count AND (
                  study_rooms.created_at < :cursor_created_at
                  OR (study_rooms.created_at = :cursor_created_at AND study_rooms.id < :cursor_id)
              ))
          )]
        ORDER BY online_member_count DESC, study_rooms.created_at DESC, study_rooms.id DESC
        LIMIT :limit + 1;
        """
        online_member_count = (
            sa.select(sa.func.count(sa.distinct(StudySessionModel.user_id)))
            .select_from(StudySessionModel)
            .join(
                RoomMembershipModel,
                sa.and_(
                    RoomMembershipModel.room_id == StudySessionModel.room_id,
                    RoomMembershipModel.user_id == StudySessionModel.user_id,
                    RoomMembershipModel.status == domain.MembershipStatus.ACTIVE,
                ),
            )
            .where(
                StudySessionModel.room_id == StudyRoomModel.id,
                _fresh_active_session_condition(
                    max_open_session_minutes=max_open_session_minutes,
                    timer_grace_minutes=timer_grace_minutes,
                ),
            )
            .correlate(StudyRoomModel)
            .scalar_subquery()
        )
        statement = sa.select(
            StudyRoomModel.id,
            StudyRoomModel.name,
            StudyRoomModel.image,
            StudyRoomModel.visibility,
            StudyRoomModel.join_policy,
            StudyRoomModel.created_at,
            online_member_count,
        ).where(
            *self._room_scope_conditions(
                text=text,
                join_policy=join_policy,
                user_id=user_id,
                exact_room_id=exact_room_id,
            )
        )
        if cursor is not None:
            cursor_count, cursor_created_at, cursor_id = cursor
            statement = statement.where(
                sa.or_(
                    online_member_count < cursor_count,
                    sa.and_(
                        online_member_count == cursor_count,
                        sa.or_(
                            StudyRoomModel.created_at < cursor_created_at,
                            sa.and_(
                                StudyRoomModel.created_at == cursor_created_at,
                                StudyRoomModel.id < cursor_id,
                            ),
                        ),
                    ),
                )
            )
        statement = statement.order_by(
            online_member_count.desc(),
            StudyRoomModel.created_at.desc(),
            StudyRoomModel.id.desc(),
        ).limit(limit + 1)
        rows = (await session.execute(statement)).tuples().all()
        return [
            OnlineMemberCountRoomProjection(
                id=domain.RoomId(room_id),
                name=name,
                image=image,
                visibility=visibility,
                join_policy=join_policy_value,
                created_at=created_at,
                online_member_count=online_member_count_value,
            )
            for (
                room_id,
                name,
                image,
                visibility,
                join_policy_value,
                created_at,
                online_member_count_value,
            ) in rows
        ]

    async def memberships(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        cursor: tuple[datetime, domain.UserId] | None,
        limit: int,
    ) -> list[RoomMembershipModel]:
        """
        SELECT room_id, user_id, joined_at, role, status, left_at
        FROM study_room_memberships
        WHERE room_id = :room_id
          AND status = 'ACTIVE'
          [AND (joined_at > :cursor_joined_at OR (joined_at = :cursor_joined_at AND user_id > :cursor_user_id))]
        ORDER BY joined_at, user_id
        LIMIT :limit + 1;
        """
        statement = sa.select(RoomMembershipModel).where(
            RoomMembershipModel.room_id == room_id,
            RoomMembershipModel.status == domain.MembershipStatus.ACTIVE,
        )

        if cursor is not None:
            cursor_joined_at, cursor_user_id = cursor
            statement = statement.where(
                sa.or_(
                    RoomMembershipModel.joined_at > cursor_joined_at,
                    sa.and_(
                        RoomMembershipModel.joined_at == cursor_joined_at,
                        RoomMembershipModel.user_id > cursor_user_id,
                    ),
                )
            )

        statement = statement.order_by(
            RoomMembershipModel.joined_at, RoomMembershipModel.user_id
        ).limit(limit + 1)

        return list((await session.scalars(statement)).all())

    async def pending_requests(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        cursor: tuple[datetime, domain.JoinRequestId] | None,
        limit: int,
    ) -> list[RoomJoinRequestModel]:
        """
        SELECT id, room_id, user_id, requested_at, status, decided_at, decided_by
        FROM study_room_join_requests
        WHERE room_id = :room_id
          AND status = 'PENDING'
          [AND (requested_at > :cursor_requested_at OR (requested_at = :cursor_requested_at AND id > :cursor_id))]
        ORDER BY requested_at, id
        LIMIT :limit + 1;
        """
        statement = sa.select(RoomJoinRequestModel).where(
            RoomJoinRequestModel.room_id == room_id,
            RoomJoinRequestModel.status == domain.JoinRequestStatus.PENDING,
        )

        if cursor is not None:
            cursor_requested_at, cursor_id = cursor
            statement = statement.where(
                sa.or_(
                    RoomJoinRequestModel.requested_at > cursor_requested_at,
                    sa.and_(
                        RoomJoinRequestModel.requested_at == cursor_requested_at,
                        RoomJoinRequestModel.id > cursor_id,
                    ),
                )
            )

        statement = statement.order_by(
            RoomJoinRequestModel.requested_at, RoomJoinRequestModel.id
        ).limit(limit + 1)

        return list((await session.scalars(statement)).all())

    async def get_daily_study_statistics(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        started_at_from: datetime,
        started_at_to: datetime,
        timezone_name: str = "Asia/Tehran",
    ) -> list[DailyStudyStatisticProjection]:
        """
        SELECT
            CAST(TIMEZONE(:timezone_name, started_at) AS DATE) AS study_date,
            CAST(COALESCE(SUM(FLOOR(EXTRACT(epoch FROM completed_at - started_at) / 60)), 0) AS BIGINT) AS total_minutes
        FROM study_sessions_v2
        WHERE user_id = :user_id
          AND status = 'COMPLETED'
          AND started_at >= :started_at_from
          AND started_at < :started_at_to
        GROUP BY study_date
        ORDER BY study_date;
        """
        local_started_at = sa.func.timezone(
            timezone_name,
            StudySessionModel.started_at,
        )
        study_date = sa.cast(local_started_at, sa.Date).label("study_date")
        elapsed_minutes = sa.func.floor(
            sa.extract(
                "epoch",
                StudySessionModel.completed_at - StudySessionModel.started_at,
            )
            / 60
        )
        total_minutes = sa.cast(
            sa.func.coalesce(sa.func.sum(elapsed_minutes), 0),
            sa.BigInteger,
        ).label("total_minutes")

        statement = (
            sa.select(study_date, total_minutes)
            .where(
                StudySessionModel.user_id == user_id,
                StudySessionModel.status == domain.StudySessionStatus.COMPLETED,
                StudySessionModel.started_at >= started_at_from,
                StudySessionModel.started_at < started_at_to,
            )
            .group_by(study_date)
            .order_by(study_date)
        )
        rows = (await session.execute(statement)).tuples().all()

        return [
            DailyStudyStatisticProjection(
                study_date=row[0],
                total_minutes=int(row[1]),
            )
            for row in rows
        ]

    async def get_monthly_study_statistics(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        started_at_from: datetime,
        started_at_to: datetime,
        timezone_name: str = "Asia/Tehran",
    ) -> list[MonthlyStudyStatisticProjection]:
        """
        SELECT
            CAST(EXTRACT(year FROM TIMEZONE(:timezone_name, started_at)) AS INTEGER) AS study_year,
            CAST(EXTRACT(month FROM TIMEZONE(:timezone_name, started_at)) AS INTEGER) AS study_month,
            CAST(COALESCE(SUM(FLOOR(EXTRACT(epoch FROM completed_at - started_at) / 60)), 0) AS BIGINT) AS total_minutes
        FROM study_sessions_v2
        WHERE user_id = :user_id
          AND status = 'COMPLETED'
          AND started_at >= :started_at_from
          AND started_at < :started_at_to
        GROUP BY study_year, study_month
        ORDER BY study_year, study_month;
        """
        local_started_at = sa.func.timezone(
            timezone_name,
            StudySessionModel.started_at,
        )
        study_year = sa.cast(sa.extract("year", local_started_at), sa.Integer).label(
            "study_year"
        )
        study_month = sa.cast(sa.extract("month", local_started_at), sa.Integer).label(
            "study_month"
        )
        elapsed_minutes = sa.func.floor(
            sa.extract(
                "epoch",
                StudySessionModel.completed_at - StudySessionModel.started_at,
            )
            / 60
        )
        total_minutes = sa.cast(
            sa.func.coalesce(sa.func.sum(elapsed_minutes), 0),
            sa.BigInteger,
        ).label("total_minutes")

        statement = (
            sa.select(study_year, study_month, total_minutes)
            .where(
                StudySessionModel.user_id == user_id,
                StudySessionModel.status == domain.StudySessionStatus.COMPLETED,
                StudySessionModel.started_at >= started_at_from,
                StudySessionModel.started_at < started_at_to,
            )
            .group_by(study_year, study_month)
            .order_by(study_year, study_month)
        )
        rows = (await session.execute(statement)).tuples().all()
        return [
            MonthlyStudyStatisticProjection(
                study_year=int(row[0]),
                study_month=int(row[1]),
                total_minutes=int(row[2]),
            )
            for row in rows
        ]


class PostgresStudyBlockSessionLookup:
    def __init__(self, session_repo: StudySessionRepo | None = None) -> None:
        self._repo = session_repo or StudySessionRepo()

    async def get_completed_seconds(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        plan_block_id: UUID,
    ) -> int:
        """
        SELECT
            plan_block_id,
            CAST(FLOOR(COALESCE(SUM(EXTRACT(epoch FROM completed_at - started_at)), 0)) AS BIGINT)
        FROM study_sessions_v2
        WHERE user_id = :user_id
          AND plan_block_id IN (:plan_block_id)
          AND status = 'COMPLETED'
        GROUP BY plan_block_id;
        """
        durations = await self._repo.completed_seconds_by_planned_blocks(
            session,
            user_id=domain.UserId(user_id),
            plan_block_ids=(domain.PlanBlockId(plan_block_id),),
        )
        return durations.get(domain.PlanBlockId(plan_block_id), 0)
