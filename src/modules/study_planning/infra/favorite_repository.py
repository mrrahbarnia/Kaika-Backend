from dataclasses import dataclass
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import (
    ActivityBlockDetailsPayload,
    BlockDetailsPayload,
    FavoriteStudyPlanBlockModel,
    FavoriteStudyPlanModel,
    FavoriteStudyPlanOwnerModel,
    FavoriteStudyPlanTodoModel,
    LearningBlockDetailsPayload,
    QuestionsBlockDetailsPayload,
    VideoBlockDetailsPayload,
)
from .repository import StudyPlanRepo


@dataclass(frozen=True, kw_only=True)
class FavoritePlanSummaryRecord:
    favorite_plan_id: domain.FavoritePlanId
    owner_id: domain.CreatorId
    name: str
    revision: int
    created_at: datetime
    updated_at: datetime


class FavoriteStudyPlanRepo:
    async def reserve_owner_slot(
        self, session: AsyncSession, owner_id: domain.CreatorId, limit: int
    ) -> bool:
        """
        INSERT INTO favorite_study_plan_owners (owner_id, favorite_count)
        VALUES (:owner_id, 1)
        ON CONFLICT (owner_id) DO UPDATE SET
            favorite_count = favorite_study_plan_owners.favorite_count + 1
        WHERE favorite_study_plan_owners.favorite_count < :limit
        RETURNING favorite_study_plan_owners.owner_id;
        """
        statement = (
            pg_insert(FavoriteStudyPlanOwnerModel)
            .values(
                {
                    FavoriteStudyPlanOwnerModel.owner_id: owner_id,
                    FavoriteStudyPlanOwnerModel.favorite_count: 1,
                }
            )
            .on_conflict_do_update(
                index_elements=[FavoriteStudyPlanOwnerModel.owner_id],
                set_={
                    FavoriteStudyPlanOwnerModel.favorite_count: FavoriteStudyPlanOwnerModel.favorite_count
                    + 1
                },
                where=FavoriteStudyPlanOwnerModel.favorite_count < limit,
            )
            .returning(FavoriteStudyPlanOwnerModel.owner_id)
        )
        return (await session.scalar(statement)) is not None

    async def release_owner_slot(
        self, session: AsyncSession, owner_id: domain.CreatorId
    ) -> None:
        """
        UPDATE favorite_study_plan_owners
        SET favorite_count = favorite_study_plan_owners.favorite_count - 1
        WHERE favorite_study_plan_owners.owner_id = :owner_id;
        """
        await session.execute(
            sa.update(FavoriteStudyPlanOwnerModel)
            .where(FavoriteStudyPlanOwnerModel.owner_id == owner_id)
            .values(
                {
                    FavoriteStudyPlanOwnerModel.favorite_count: FavoriteStudyPlanOwnerModel.favorite_count
                    - 1
                }
            )
        )

    async def add(self, session: AsyncSession, plan: domain.FavoriteStudyPlan) -> None:
        """
        INSERT INTO favorite_study_plans (id, owner_id, name, revision, created_at, updated_at)
        VALUES (:favorite_plan_id, :owner_id, :name, :revision, :created_at, :updated_at);

        -- And writes child todos and blocks via _write_children.
        """
        await session.execute(
            sa.insert(FavoriteStudyPlanModel).values(self._root_values(plan))
        )
        await self._write_children(session, plan)

    async def get_by_id(
        self, session: AsyncSession, plan_id: domain.FavoritePlanId
    ) -> domain.FavoriteStudyPlan | None:
        """
        SELECT * FROM favorite_study_plans WHERE id = :plan_id;

        -- And loads child todos and blocks via _load.
        """
        root = await session.scalar(
            sa.select(FavoriteStudyPlanModel).where(
                FavoriteStudyPlanModel.id == plan_id
            )
        )
        if root is None:
            return None

        return await self._load(session, root)

    async def list_for_owner(
        self, session: AsyncSession, owner_id: domain.CreatorId
    ) -> tuple[FavoritePlanSummaryRecord, ...]:
        """
        SELECT * FROM favorite_study_plans
        WHERE owner_id = :owner_id
        ORDER BY updated_at DESC, id;
        """
        roots = (
            await session.scalars(
                sa.select(FavoriteStudyPlanModel)
                .where(FavoriteStudyPlanModel.owner_id == owner_id)
                .order_by(
                    FavoriteStudyPlanModel.updated_at.desc(), FavoriteStudyPlanModel.id
                )
            )
        ).all()
        return tuple(
            FavoritePlanSummaryRecord(
                favorite_plan_id=root.id,
                owner_id=root.owner_id,
                name=root.name,
                revision=root.revision,
                created_at=root.created_at,
                updated_at=root.updated_at,
            )
            for root in roots
        )

    async def update(
        self,
        session: AsyncSession,
        plan: domain.FavoriteStudyPlan,
        expected_revision: int,
    ) -> bool:
        """
        UPDATE favorite_study_plans
        SET id = :id, owner_id = :owner_id, name = :name, revision = :revision, created_at = :created_at, updated_at = :updated_at
        WHERE id = :favorite_plan_id AND owner_id = :owner_id AND revision = :expected_revision
        RETURNING id;

        DELETE FROM favorite_study_plan_todos WHERE plan_id = :favorite_plan_id;
        DELETE FROM favorite_study_plan_blocks WHERE plan_id = :favorite_plan_id;

        -- And re-inserts child todos and blocks via _write_children.
        """
        updated = await session.scalar(
            sa.update(FavoriteStudyPlanModel)
            .where(
                FavoriteStudyPlanModel.id == plan.favorite_plan_id,
                FavoriteStudyPlanModel.owner_id == plan.owner_id,
                FavoriteStudyPlanModel.revision == expected_revision,
            )
            .values(self._root_values(plan))
            .returning(FavoriteStudyPlanModel.id)
        )
        if updated is None:
            return False

        await session.execute(
            sa.delete(FavoriteStudyPlanTodoModel).where(
                FavoriteStudyPlanTodoModel.plan_id == plan.favorite_plan_id
            )
        )
        await session.execute(
            sa.delete(FavoriteStudyPlanBlockModel).where(
                FavoriteStudyPlanBlockModel.plan_id == plan.favorite_plan_id
            )
        )
        await self._write_children(session, plan)
        return True

    async def delete(
        self,
        session: AsyncSession,
        plan_id: domain.FavoritePlanId,
        owner_id: domain.CreatorId,
    ) -> bool:
        """
        DELETE FROM favorite_study_plans
        WHERE id = :plan_id AND owner_id = :owner_id
        RETURNING owner_id;

        -- And calls release_owner_slot.
        """
        deleted = await session.scalar(
            sa.delete(FavoriteStudyPlanModel)
            .where(
                FavoriteStudyPlanModel.id == plan_id,
                FavoriteStudyPlanModel.owner_id == owner_id,
            )
            .returning(FavoriteStudyPlanModel.owner_id)
        )
        if deleted is None:
            return False

        await self.release_owner_slot(session, owner_id)
        return True

    @staticmethod
    def _root_values(plan: domain.FavoriteStudyPlan) -> dict[Any, Any]:
        values: dict[Any, Any] = {
            FavoriteStudyPlanModel.id: plan.favorite_plan_id,
            FavoriteStudyPlanModel.owner_id: plan.owner_id,
            FavoriteStudyPlanModel.name: plan.name,
            FavoriteStudyPlanModel.revision: plan.revision,
            FavoriteStudyPlanModel.created_at: plan.created_at,
            FavoriteStudyPlanModel.updated_at: plan.updated_at,
        }
        return values

    async def _write_children(
        self, session: AsyncSession, plan: domain.FavoriteStudyPlan
    ) -> None:
        """
        INSERT INTO favorite_study_plan_todos (id, plan_id, kind, scheduled_time, text, position)
        VALUES (:id, :plan_id, :kind, :time, :text, :position), ...;

        INSERT INTO favorite_study_plan_blocks (id, plan_id, start_time, end_time, kind, details)
        VALUES (:id, :plan_id, :start_time, :end_time, :kind, :details), ...;
        """
        todos: list[dict[Any, Any]] = [
            {
                FavoriteStudyPlanTodoModel.id: todo.todo_id,
                FavoriteStudyPlanTodoModel.plan_id: plan.favorite_plan_id,
                FavoriteStudyPlanTodoModel.kind: todo.kind,
                FavoriteStudyPlanTodoModel.scheduled_time: todo.time,
                FavoriteStudyPlanTodoModel.text: todo.text,
                FavoriteStudyPlanTodoModel.position: position,
            }
            for position, todo in enumerate(plan.todos)
        ]
        if todos:
            await session.execute(sa.insert(FavoriteStudyPlanTodoModel).values(todos))

        blocks: list[dict[Any, Any]] = [
            {
                FavoriteStudyPlanBlockModel.id: block.block_id,
                FavoriteStudyPlanBlockModel.plan_id: plan.favorite_plan_id,
                FavoriteStudyPlanBlockModel.start_time: block.start_time,
                FavoriteStudyPlanBlockModel.end_time: block.end_time,
                FavoriteStudyPlanBlockModel.kind: block.kind,
                FavoriteStudyPlanBlockModel.details: self._block_details(block),
            }
            for block in plan.blocks
        ]
        if blocks:
            await session.execute(sa.insert(FavoriteStudyPlanBlockModel).values(blocks))

    @staticmethod
    def _block_details(block: domain.FavoriteBlock) -> BlockDetailsPayload:
        if block.kind is domain.BlockKind.ACTIVITY:
            if block.activity_type is None:
                raise domain.InvalidStudyPlan("favorite activity detail is invalid")
            activity_payload: ActivityBlockDetailsPayload = {
                "activity_type": block.activity_type.value,
                "note": block.note,
            }
            return activity_payload
        if block.kind in (domain.BlockKind.STUDY, domain.BlockKind.REVIEW):
            if block.catalog_id is None or block.material is None:
                raise domain.InvalidStudyPlan("favorite material detail is invalid")
            learning_payload: LearningBlockDetailsPayload = {
                "catalog_id": str(block.catalog_id),
                "material": block.material.value,
                "resource_ids": [str(item) for item in block.resource_ids],
                "note": block.note,
            }
            return learning_payload
        if block.kind is domain.BlockKind.VIDEO:
            if block.catalog_id is None:
                raise domain.InvalidStudyPlan("favorite video detail is invalid")
            video_payload: VideoBlockDetailsPayload = {
                "catalog_id": str(block.catalog_id),
                "instructor_ids": [str(item) for item in block.instructor_ids],
                "note": block.note,
            }
            return video_payload
        if block.kind is domain.BlockKind.QUESTIONS:
            if (
                block.catalog_id is None
                or block.question_type is None
                or block.question_mode is None
                or block.question_origin is None
            ):
                raise domain.InvalidStudyPlan("favorite question detail is invalid")
            questions_payload: QuestionsBlockDetailsPayload = {
                "catalog_id": str(block.catalog_id),
                "question_type": block.question_type.value,
                "question_mode": block.question_mode.value,
                "question_origin": block.question_origin.value,
                "suggested_question_count": block.suggested_question_count,
                "resource_ids": [str(item) for item in block.resource_ids],
                "note": block.note,
            }
            return questions_payload
        raise domain.InvalidStudyPlan("favorite block kind is invalid")

    async def _load(
        self, session: AsyncSession, root: FavoriteStudyPlanModel
    ) -> domain.FavoriteStudyPlan:
        """
        SELECT * FROM favorite_study_plan_todos WHERE plan_id = :plan_id ORDER BY position;
        SELECT * FROM favorite_study_plan_blocks WHERE plan_id = :plan_id ORDER BY start_time;
        """
        todo_models = (
            await session.scalars(
                sa.select(FavoriteStudyPlanTodoModel)
                .where(FavoriteStudyPlanTodoModel.plan_id == root.id)
                .order_by(FavoriteStudyPlanTodoModel.position)
            )
        ).all()
        block_models = (
            await session.scalars(
                sa.select(FavoriteStudyPlanBlockModel)
                .where(FavoriteStudyPlanBlockModel.plan_id == root.id)
                .order_by(FavoriteStudyPlanBlockModel.start_time)
            )
        ).all()
        todos = tuple(
            domain.FavoriteTodo(
                todo_id=item.id,
                kind=item.kind,
                time=item.scheduled_time,
                text=item.text,
            )
            for item in todo_models
        )
        blocks = tuple(self._block(item) for item in block_models)
        return domain.FavoriteStudyPlan.rehydrate(
            favorite_plan_id=root.id,
            owner_id=root.owner_id,
            name=root.name,
            todos=todos,
            blocks=blocks,
            revision=root.revision,
            created_at=root.created_at,
            updated_at=root.updated_at,
        )

    @staticmethod
    def _block(model: FavoriteStudyPlanBlockModel) -> domain.FavoriteBlock:
        semantic = StudyPlanRepo.decode_block_details(model.kind, model.details)
        return domain.FavoriteBlock(
            block_id=model.id,
            kind=model.kind,
            start_time=model.start_time,
            end_time=model.end_time,
            activity_type=semantic.activity_type,
            catalog_id=semantic.catalog_id,
            material=semantic.material,
            question_type=semantic.question_type,
            question_mode=semantic.question_mode,
            question_origin=semantic.question_origin,
            suggested_question_count=semantic.suggested_question_count,
            resource_ids=semantic.resource_ids,
            instructor_ids=semantic.instructor_ids,
            note=semantic.note,
        )
