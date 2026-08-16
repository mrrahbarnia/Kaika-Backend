from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import (
    RoomContributionModel,
    RoomJoinRequestModel,
    RoomLevelCriterionModel,
    RoomMembershipModel,
    RoomProgressionModel,
    StudyRoomCategoryModel,
    StudyRoomModel,
    StudySessionModel,
    XPGrantReceiptModel,
)


class StudyRoomRepo:
    async def add(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        session.add(
            StudyRoomModel(
                id=room.room_id,
                owner_id=room.owner_id,
                name=room.name,
                description=room.description,
                visibility=room.visibility.value,
                join_policy=room.join_policy.value,
                capacity=room.capacity,
                invitation_code=room.invitation_code,
                status=room.status.value,
                created_at=room.created_at,
                closes_at=room.closes_at,
                archived_at=room.archived_at,
                deleted_at=room.deleted_at,
                deleted_by=room.deleted_by,
            )
        )
        session.add_all(
            StudyRoomCategoryModel(room_id=room.room_id, category_id=category_id)
            for category_id in room.category_ids
        )
        session.add_all(self._membership_model(room.room_id, item) for item in room.memberships)
        session.add_all(self._request_model(room.room_id, item) for item in room.join_requests)
        await session.flush()

    async def get(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.StudyRoom | None:
        model = await session.get(StudyRoomModel, room_id)
        if model is None:
            return None
        return await self._hydrate(session, model)

    async def get_for_update(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.StudyRoom | None:
        statement = (
            sa.select(StudyRoomModel)
            .where(StudyRoomModel.id == room_id)
            .with_for_update()
        )
        model = await session.scalar(statement)
        if model is None:
            return None
        return await self._hydrate(session, model)

    async def save(self, session: AsyncSession, room: domain.StudyRoom) -> None:
        statement = (
            sa.update(StudyRoomModel)
            .where(StudyRoomModel.id == room.room_id)
            .values(
                owner_id=room.owner_id,
                status=room.status.value,
                archived_at=room.archived_at,
                deleted_at=room.deleted_at,
                deleted_by=room.deleted_by,
            )
        )
        await session.execute(statement)

        for membership in room.memberships:
            model = self._membership_model(room.room_id, membership)
            membership_statement = pg_insert(RoomMembershipModel).values(
                room_id=model.room_id,
                user_id=model.user_id,
                joined_at=model.joined_at,
                role=model.role,
                status=model.status,
                left_at=model.left_at,
            )
            membership_statement = membership_statement.on_conflict_do_update(
                index_elements=["room_id", "user_id", "joined_at"],
                set_={
                    "role": membership_statement.excluded.role,
                    "status": membership_statement.excluded.status,
                    "left_at": membership_statement.excluded.left_at,
                },
            )
            await session.execute(membership_statement)

        for request in room.join_requests:
            model = self._request_model(room.room_id, request)
            request_statement = pg_insert(RoomJoinRequestModel).values(
                id=model.id,
                room_id=model.room_id,
                user_id=model.user_id,
                requested_at=model.requested_at,
                status=model.status,
                decided_at=model.decided_at,
                decided_by=model.decided_by,
            )
            request_statement = request_statement.on_conflict_do_update(
                index_elements=["id"],
                set_={
                    "status": request_statement.excluded.status,
                    "decided_at": request_statement.excluded.decided_at,
                    "decided_by": request_statement.excluded.decided_by,
                },
            )
            await session.execute(request_statement)

        await session.flush()

    async def active_membership_snapshots(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        occurred_at: datetime,
    ) -> list[domain.ActiveMembershipSnapshot]:
        statement = sa.select(RoomMembershipModel).where(
            RoomMembershipModel.user_id == user_id,
            RoomMembershipModel.status == domain.MembershipStatus.ACTIVE.value,
            RoomMembershipModel.joined_at <= occurred_at,
        )
        models = (await session.scalars(statement)).all()
        return [
            domain.ActiveMembershipSnapshot(
                room_id=domain.RoomId(model.room_id),
                user_id=domain.UserId(model.user_id),
                joined_at=model.joined_at,
            )
            for model in models
        ]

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
            visibility=domain.RoomVisibility(model.visibility),
            join_policy=domain.RoomJoinPolicy(model.join_policy),
            capacity=model.capacity,
            invitation_code=model.invitation_code,
            category_ids=frozenset(domain.CategoryId(item) for item in category_ids),
            created_at=model.created_at,
            closes_at=model.closes_at,
            status=domain.RoomStatus(model.status),
            archived_at=model.archived_at,
            deleted_at=model.deleted_at,
            deleted_by=domain.UserId(model.deleted_by) if model.deleted_by else None,
            memberships=tuple(
                domain.RoomMembership(
                    user_id=domain.UserId(item.user_id),
                    role=domain.MembershipRole(item.role),
                    joined_at=item.joined_at,
                    status=domain.MembershipStatus(item.status),
                    left_at=item.left_at,
                )
                for item in memberships
            ),
            join_requests=tuple(
                domain.RoomJoinRequest(
                    request_id=domain.JoinRequestId(item.id),
                    user_id=domain.UserId(item.user_id),
                    requested_at=item.requested_at,
                    status=domain.JoinRequestStatus(item.status),
                    decided_at=item.decided_at,
                    decided_by=domain.UserId(item.decided_by)
                    if item.decided_by
                    else None,
                )
                for item in requests
            ),
        )

    @staticmethod
    def _membership_model(
        room_id: domain.RoomId, membership: domain.RoomMembership
    ) -> RoomMembershipModel:
        return RoomMembershipModel(
            room_id=room_id,
            user_id=membership.user_id,
            joined_at=membership.joined_at,
            role=membership.role.value,
            status=membership.status.value,
            left_at=membership.left_at,
        )

    @staticmethod
    def _request_model(
        room_id: domain.RoomId, request: domain.RoomJoinRequest
    ) -> RoomJoinRequestModel:
        return RoomJoinRequestModel(
            id=request.request_id,
            room_id=room_id,
            user_id=request.user_id,
            requested_at=request.requested_at,
            status=request.status.value,
            decided_at=request.decided_at,
            decided_by=request.decided_by,
        )


class StudySessionRepo:
    async def add(self, session: AsyncSession, study_session: domain.StudySession) -> None:
        session.add(self._model(study_session))
        await session.flush()

    async def get_for_update(
        self, session: AsyncSession, session_id: domain.SessionId
    ) -> domain.StudySession | None:
        statement = (
            sa.select(StudySessionModel)
            .where(StudySessionModel.id == session_id)
            .with_for_update()
        )
        model = await session.scalar(statement)
        return self._domain(model) if model else None

    async def get_active_for_user(
        self,
        session: AsyncSession,
        user_id: domain.UserId,
        *,
        for_update: bool = False,
    ) -> domain.StudySession | None:
        statement = sa.select(StudySessionModel).where(
            StudySessionModel.user_id == user_id,
            StudySessionModel.status == domain.StudySessionStatus.ACTIVE.value,
        )
        if for_update:
            statement = statement.with_for_update()
        model = await session.scalar(statement)
        return self._domain(model) if model else None

    async def save(self, session: AsyncSession, study_session: domain.StudySession) -> None:
        statement = (
            sa.update(StudySessionModel)
            .where(StudySessionModel.id == study_session.session_id)
            .values(
                status=study_session.status.value,
                completed_at=study_session.completed_at,
            )
        )
        await session.execute(statement)
        await session.flush()

    async def snapshots_for_user(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        occurred_at: datetime,
    ) -> list[domain.SessionSnapshot]:
        statement = sa.select(StudySessionModel).where(
            StudySessionModel.user_id == user_id,
            StudySessionModel.started_at <= occurred_at,
        )
        models = (await session.scalars(statement)).all()
        return [
            domain.SessionSnapshot(
                room_id=domain.RoomId(model.room_id),
                user_id=domain.UserId(model.user_id),
                started_at=model.started_at,
            )
            for model in models
        ]

    @staticmethod
    def _model(study_session: domain.StudySession) -> StudySessionModel:
        return StudySessionModel(
            id=study_session.session_id,
            room_id=study_session.room_id,
            user_id=study_session.user_id,
            started_at=study_session.started_at,
            status=study_session.status.value,
            completed_at=study_session.completed_at,
        )

    @staticmethod
    def _domain(model: StudySessionModel) -> domain.StudySession:
        return domain.StudySession.rehydrate(
            session_id=domain.SessionId(model.id),
            room_id=domain.RoomId(model.room_id),
            user_id=domain.UserId(model.user_id),
            started_at=model.started_at,
            status=domain.StudySessionStatus(model.status),
            completed_at=model.completed_at,
        )


class RoomProgressionRepo:
    async def add_empty(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> None:
        session.add(
            RoomProgressionModel(
                room_id=room_id, current_level=1, total_contribution_xp=0
            )
        )
        await session.flush()

    async def get_for_update(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> domain.RoomProgression | None:
        statement = (
            sa.select(RoomProgressionModel)
            .where(RoomProgressionModel.room_id == room_id)
            .with_for_update()
        )
        model = await session.scalar(statement)
        if model is None:
            return None
        return await self._hydrate(session, model)

    async def save(
        self, session: AsyncSession, progression: domain.RoomProgression
    ) -> None:
        await session.execute(
            sa.update(RoomProgressionModel)
            .where(RoomProgressionModel.room_id == progression.room_id)
            .values(
                current_level=progression.current_level,
                total_contribution_xp=progression.total_contribution_xp,
            )
        )
        for contribution in progression.contributions:
            statement = pg_insert(RoomContributionModel).values(
                id=contribution.contribution_id,
                room_id=contribution.room_id,
                user_id=contribution.user_id,
                xp_transaction_id=contribution.xp_transaction_id,
                amount=contribution.amount,
                occurred_at=contribution.occurred_at,
            )
            await session.execute(
                statement.on_conflict_do_nothing(index_elements=["xp_transaction_id"])
            )
        await session.flush()

    async def requirements(
        self, session: AsyncSession
    ) -> list[domain.RoomLevelRequirement]:
        statement = (
            sa.select(RoomLevelCriterionModel)
            .where(
                RoomLevelCriterionModel.metric
                == domain.LevelCriterionMetric.CONTRIBUTION_XP.value
            )
            .order_by(RoomLevelCriterionModel.level)
        )
        models = (await session.scalars(statement)).all()
        return [
            domain.RoomLevelRequirement(
                level=model.level, cumulative_xp_required=model.threshold
            )
            for model in models
        ]

    async def try_add_receipt(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        xp_transaction_id: domain.XPTransactionId,
        user_id: domain.UserId,
        processed_at: datetime,
    ) -> bool:
        statement = (
            pg_insert(XPGrantReceiptModel)
            .values(
                event_id=event_id,
                xp_transaction_id=xp_transaction_id,
                user_id=user_id,
                processed_at=processed_at,
                room_id=None,
                contribution_id=None,
            )
            .on_conflict_do_nothing()
            .returning(XPGrantReceiptModel.event_id)
        )
        inserted = await session.scalar(statement)
        return inserted is not None

    async def complete_receipt(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        room_id: domain.RoomId,
        contribution_id: domain.ContributionId,
    ) -> None:
        await session.execute(
            sa.update(XPGrantReceiptModel)
            .where(XPGrantReceiptModel.event_id == event_id)
            .values(room_id=room_id, contribution_id=contribution_id)
        )
        await session.flush()

    async def _hydrate(
        self, session: AsyncSession, model: RoomProgressionModel
    ) -> domain.RoomProgression:
        statement = (
            sa.select(RoomContributionModel)
            .where(RoomContributionModel.room_id == model.room_id)
            .order_by(RoomContributionModel.occurred_at, RoomContributionModel.id)
        )
        contributions = (await session.scalars(statement)).all()
        return domain.RoomProgression(
            room_id=domain.RoomId(model.room_id),
            current_level=model.current_level,
            total_contribution_xp=model.total_contribution_xp,
            contributions=tuple(
                domain.RoomContribution(
                    contribution_id=domain.ContributionId(item.id),
                    room_id=domain.RoomId(item.room_id),
                    user_id=domain.UserId(item.user_id),
                    xp_transaction_id=domain.XPTransactionId(item.xp_transaction_id),
                    amount=item.amount,
                    occurred_at=item.occurred_at,
                )
                for item in contributions
            ),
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
            StudyRoomModel.status == domain.RoomStatus.ACTIVE.value,
            StudyRoomModel.visibility == domain.RoomVisibility.VISIBLE.value,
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
            statement = statement.where(
                StudyRoomModel.join_policy == join_policy.value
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
            RoomMembershipModel.status == domain.MembershipStatus.ACTIVE.value,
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
            RoomJoinRequestModel.status == domain.JoinRequestStatus.PENDING.value,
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

    async def progression(
        self, session: AsyncSession, room_id: domain.RoomId
    ) -> RoomProgressionModel | None:
        return await session.get(RoomProgressionModel, room_id)

    async def contributions(
        self,
        session: AsyncSession,
        *,
        room_id: domain.RoomId,
        cursor: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[RoomContributionModel]:
        statement = sa.select(RoomContributionModel).where(
            RoomContributionModel.room_id == room_id
        )
        if cursor is not None:
            cursor_occurred_at, cursor_id = cursor
            statement = statement.where(
                sa.or_(
                    RoomContributionModel.occurred_at < cursor_occurred_at,
                    sa.and_(
                        RoomContributionModel.occurred_at == cursor_occurred_at,
                        RoomContributionModel.id < cursor_id,
                    ),
                )
            )
        statement = statement.order_by(
            RoomContributionModel.occurred_at.desc(), RoomContributionModel.id.desc()
        ).limit(limit + 1)
        return list((await session.scalars(statement)).all())
