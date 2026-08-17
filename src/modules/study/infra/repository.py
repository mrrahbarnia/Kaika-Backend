from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from .db_models import (
    RoomJoinRequestModel,
    RoomMembershipModel,
    StudyRoomCategoryModel,
    StudyRoomModel,
    StudySessionModel,
)


class StudyRoomRepo:
    async def add(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        await session.execute(
            sa.insert(StudyRoomModel).values(
                {
                    StudyRoomModel.id: room.room_id,
                    StudyRoomModel.owner_id: room.owner_id,
                    StudyRoomModel.name: room.name,
                    StudyRoomModel.description: room.description,
                    StudyRoomModel.visibility: room.visibility,
                    StudyRoomModel.join_policy: room.join_policy,
                    StudyRoomModel.capacity: room.capacity,
                    StudyRoomModel.invitation_code: room.invitation_code,
                    StudyRoomModel.status: room.status,
                    StudyRoomModel.created_at: room.created_at,
                    StudyRoomModel.closes_at: room.closes_at,
                    StudyRoomModel.archived_at: room.archived_at,
                    StudyRoomModel.deleted_at: room.deleted_at,
                    StudyRoomModel.deleted_by: room.deleted_by,
                }
            )
        )
        if room.category_ids:
            await session.execute(
                sa.insert(StudyRoomCategoryModel).values(
                    [
                        {
                            StudyRoomCategoryModel.room_id: room.room_id,
                            StudyRoomCategoryModel.category_id: category_id,
                        }
                        for category_id in room.category_ids
                    ]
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
        await session.flush()

    async def get(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.StudyRoom | None:
        model = await session.scalar(
            sa.select(StudyRoomModel).where(StudyRoomModel.id == room_id)
        )
        if model is None:
            return None
        return await self._hydrate(session, model)

    async def get_for_update(
        self,
        session: AsyncSession,
        room_id: domain.RoomId,
        *,
        db_lock: DBLock,
    ) -> domain.StudyRoom | None:
        statement = sa.select(StudyRoomModel).where(StudyRoomModel.id == room_id)
        if db_lock.is_active:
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
        return await self._hydrate(session, model)

    async def save(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        statement = (
            sa.update(StudyRoomModel)
            .where(StudyRoomModel.id == room.room_id)
            .values(
                {
                    StudyRoomModel.owner_id: room.owner_id,
                    StudyRoomModel.status: room.status,
                    StudyRoomModel.archived_at: room.archived_at,
                    StudyRoomModel.deleted_at: room.deleted_at,
                    StudyRoomModel.deleted_by: room.deleted_by,
                }
            )
        )
        await session.execute(statement)

        for membership in room.memberships:
            membership_statement = pg_insert(RoomMembershipModel).values(
                {
                    RoomMembershipModel.room_id: room.room_id,
                    RoomMembershipModel.user_id: membership.user_id,
                    RoomMembershipModel.joined_at: membership.joined_at,
                    RoomMembershipModel.role: membership.role,
                    RoomMembershipModel.status: membership.status,
                    RoomMembershipModel.left_at: membership.left_at,
                }
            )
            membership_statement = membership_statement.on_conflict_do_update(
                index_elements=["room_id", "user_id", "joined_at"],
                set_={
                    RoomMembershipModel.role: membership_statement.excluded.role,
                    RoomMembershipModel.status: membership_statement.excluded.status,
                    RoomMembershipModel.left_at: membership_statement.excluded.left_at,
                },
            )
            await session.execute(membership_statement)

        for request in room.join_requests:
            request_statement = pg_insert(RoomJoinRequestModel).values(
                {
                    RoomJoinRequestModel.id: request.request_id,
                    RoomJoinRequestModel.room_id: room.room_id,
                    RoomJoinRequestModel.user_id: request.user_id,
                    RoomJoinRequestModel.requested_at: request.requested_at,
                    RoomJoinRequestModel.status: request.status,
                    RoomJoinRequestModel.decided_at: request.decided_at,
                    RoomJoinRequestModel.decided_by: request.decided_by,
                }
            )
            request_statement = request_statement.on_conflict_do_update(
                index_elements=["id"],
                set_={
                    RoomJoinRequestModel.status: request_statement.excluded.status,
                    RoomJoinRequestModel.decided_at: request_statement.excluded.decided_at,
                    RoomJoinRequestModel.decided_by: request_statement.excluded.decided_by,
                },
            )
            await session.execute(request_statement)

        await session.flush()

    async def _hydrate(
        self, session: AsyncSession, model: StudyRoomModel
    ) -> domain.StudyRoom:
        categories_statement = sa.select(StudyRoomCategoryModel.category_id).where(
            StudyRoomCategoryModel.room_id == model.id
        )
        membership_statement = (
            sa.select(RoomMembershipModel)
            .where(RoomMembershipModel.room_id == model.id)
            .order_by(RoomMembershipModel.joined_at)
        )
        requests_statement = (
            sa.select(RoomJoinRequestModel)
            .where(RoomJoinRequestModel.room_id == model.id)
            .order_by(RoomJoinRequestModel.requested_at)
        )
        category_ids = (await session.scalars(categories_statement)).all()
        memberships = (await session.scalars(membership_statement)).all()
        requests = (await session.scalars(requests_statement)).all()

        return domain.StudyRoom.rehydrate(
            room_id=domain.RoomId(model.id),
            owner_id=domain.UserId(model.owner_id),
            name=model.name,
            description=model.description,
            visibility=model.visibility,
            join_policy=model.join_policy,
            capacity=model.capacity,
            invitation_code=model.invitation_code,
            category_ids=frozenset(domain.CategoryId(item) for item in category_ids),
            created_at=model.created_at,
            closes_at=model.closes_at,
            status=model.status,
            archived_at=model.archived_at,
            deleted_at=model.deleted_at,
            deleted_by=domain.UserId(model.deleted_by) if model.deleted_by else None,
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


class StudySessionRepo:
    async def add(
        self, session: AsyncSession, study_session: domain.StudySession
    ) -> None:
        await session.execute(
            sa.insert(StudySessionModel).values(
                {
                    StudySessionModel.id: study_session.session_id,
                    StudySessionModel.room_id: study_session.room_id,
                    StudySessionModel.user_id: study_session.user_id,
                    StudySessionModel.started_at: study_session.started_at,
                    StudySessionModel.status: study_session.status,
                    StudySessionModel.completed_at: study_session.completed_at,
                }
            )
        )
        await session.flush()

    async def get_for_update(
        self,
        session: AsyncSession,
        session_id: domain.SessionId,
        *,
        db_lock: DBLock,
    ) -> domain.StudySession | None:
        statement = sa.select(StudySessionModel).where(
            StudySessionModel.id == session_id
        )
        if db_lock.is_active:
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
        statement = sa.select(StudySessionModel).where(
            StudySessionModel.user_id == user_id,
            StudySessionModel.status == domain.StudySessionStatus.ACTIVE,
        )
        model = await session.scalar(statement)
        return self._domain(model) if model else None

    async def save(
        self, session: AsyncSession, study_session: domain.StudySession
    ) -> None:
        statement = (
            sa.update(StudySessionModel)
            .where(StudySessionModel.id == study_session.session_id)
            .values(
                {
                    StudySessionModel.status: study_session.status,
                    StudySessionModel.completed_at: study_session.completed_at,
                }
            )
        )
        await session.execute(statement)
        await session.flush()

    @staticmethod
    def _domain(model: StudySessionModel) -> domain.StudySession:
        return domain.StudySession.rehydrate(
            session_id=domain.SessionId(model.id),
            room_id=domain.RoomId(model.room_id),
            user_id=domain.UserId(model.user_id),
            started_at=model.started_at,
            status=model.status,
            completed_at=model.completed_at,
        )


class StudyReadRepo:
    async def discover_rooms(
        self,
        session: AsyncSession,
        *,
        now: datetime,
        text: str | None,
        category_ids: frozenset[domain.CategoryId],
        join_policy: domain.RoomJoinPolicy | None,
        cursor: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[StudyRoomModel]:
        statement = sa.select(StudyRoomModel).where(
            StudyRoomModel.status == domain.RoomStatus.ACTIVE,
            StudyRoomModel.visibility == domain.RoomVisibility.VISIBLE,
            sa.or_(StudyRoomModel.closes_at.is_(None), StudyRoomModel.closes_at > now),
        )
        if text:
            pattern = f"%{text.strip()}%"
            statement = statement.where(
                sa.or_(
                    StudyRoomModel.name.ilike(pattern),
                    StudyRoomModel.description.ilike(pattern),
                )
            )
        if category_ids:
            statement = statement.where(
                sa.exists(
                    sa.select(StudyRoomCategoryModel.room_id).where(
                        StudyRoomCategoryModel.room_id == StudyRoomModel.id,
                        StudyRoomCategoryModel.category_id.in_(category_ids),
                    )
                )
            )
        if join_policy is not None:
            statement = statement.where(StudyRoomModel.join_policy == join_policy)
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
        return list((await session.scalars(statement)).all())

    async def memberships(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        cursor: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[RoomMembershipModel]:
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
        cursor: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[RoomJoinRequestModel]:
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

    async def sessions(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        cursor: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[StudySessionModel]:
        statement = sa.select(StudySessionModel).where(
            StudySessionModel.user_id == user_id
        )
        if cursor is not None:
            cursor_started_at, cursor_id = cursor
            statement = statement.where(
                sa.or_(
                    StudySessionModel.started_at < cursor_started_at,
                    sa.and_(
                        StudySessionModel.started_at == cursor_started_at,
                        StudySessionModel.id < cursor_id,
                    ),
                )
            )
        statement = statement.order_by(
            StudySessionModel.started_at.desc(), StudySessionModel.id.desc()
        ).limit(limit + 1)
        return list((await session.scalars(statement)).all())
