from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import (
    StudyPlanActivityBlockModel,
    StudyPlanBlockModel,
    StudyPlanLearningBlockModel,
    StudyPlanMaterialBlockModel,
    StudyPlanMaterialResourceModel,
    StudyPlanModel,
    StudyPlanQuestionBlockModel,
    StudyPlanQuestionResourceModel,
    StudyPlanTodoModel,
    StudyPlanVideoInstructorModel,
)


@dataclass(frozen=True, kw_only=True)
class PlanSummaryBlockRecord:
    starts_at: datetime
    ends_at: datetime
    kind: domain.BlockKind
    catalog_id: domain.CatalogId | None


@dataclass(frozen=True, kw_only=True)
class PlanSummaryRecord:
    plan_id: domain.PlanId
    plan_date: date
    source: domain.PlanSource
    blocks: tuple[PlanSummaryBlockRecord, ...]


class StudyPlanRepo:
    async def add(self, session: AsyncSession, plan: domain.StudyPlan) -> None:
        await session.execute(sa.insert(StudyPlanModel).values(self._plan_values(plan)))
        await self._insert_todos(session, plan)
        await self._insert_blocks(session, plan)

    async def get_by_id(
        self,
        session: AsyncSession,
        plan_id: domain.PlanId,
    ) -> domain.StudyPlan | None:
        statement = sa.select(StudyPlanModel).where(StudyPlanModel.id == plan_id)
        model = await session.scalar(statement)

        return await self._domain(session, model) if model is not None else None

    async def get_deletion_candidate(
        self,
        session: AsyncSession,
        plan_id: domain.PlanId,
    ) -> domain.StudyPlanDeletionCandidate | None:
        statement = sa.select(StudyPlanModel).where(StudyPlanModel.id == plan_id)
        model = await session.scalar(statement)
        if model is None:
            return None
        return domain.StudyPlanDeletionCandidate(
            plan_id=model.id,
            student_id=model.student_id,
            source=model.source,
            creator_id=model.creator_id,
            plan_date=model.plan_date,
        )

    async def get_replacement_candidate(
        self,
        session: AsyncSession,
        plan_id: domain.PlanId,
    ) -> domain.StudyPlanReplacementCandidate | None:
        statement = sa.select(StudyPlanModel).where(StudyPlanModel.id == plan_id)
        model = await session.scalar(statement)
        if model is None:
            return None
        return domain.StudyPlanReplacementCandidate(
            plan_id=model.id,
            student_id=model.student_id,
            source=model.source,
            creator_id=model.creator_id,
            plan_date=model.plan_date,
            revision=model.revision,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )

    async def list_summaries_for_dates(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        plan_dates: tuple[date, ...],
    ) -> tuple[PlanSummaryRecord, ...]:
        rows = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanModel,
                        sa.Nullable(StudyPlanBlockModel.starts_at),
                        sa.Nullable(StudyPlanBlockModel.ends_at),
                        sa.Nullable(StudyPlanBlockModel.kind),
                        sa.Nullable(StudyPlanLearningBlockModel.catalog_id),
                    )
                    .outerjoin(
                        StudyPlanBlockModel,
                        StudyPlanBlockModel.plan_id == StudyPlanModel.id,
                    )
                    .outerjoin(
                        StudyPlanLearningBlockModel,
                        StudyPlanLearningBlockModel.block_id == StudyPlanBlockModel.id,
                    )
                    .where(
                        StudyPlanModel.student_id == student_id,
                        StudyPlanModel.plan_date.in_(plan_dates),
                    )
                    .order_by(
                        StudyPlanModel.plan_date,
                        StudyPlanModel.source,
                        StudyPlanBlockModel.starts_at,
                    )
                )
            )
            .tuples()
            .all()
        )

        plans: dict[
            domain.PlanId,
            tuple[StudyPlanModel, list[PlanSummaryBlockRecord]],
        ] = {}

        for plan_model, starts_at, ends_at, kind, catalog_id in rows:
            _, blocks = plans.setdefault(plan_model.id, (plan_model, []))
            if starts_at is None:
                continue
            if (ends_at is None) or (kind is None):
                raise domain.InvalidStudyPlan("plan summary block detail is invalid")
            blocks.append(
                PlanSummaryBlockRecord(
                    starts_at=starts_at,
                    ends_at=ends_at,
                    kind=kind,
                    catalog_id=catalog_id,
                )
            )

        return tuple(
            PlanSummaryRecord(
                plan_id=plan_id,
                plan_date=plan_model.plan_date,
                source=plan_model.source,
                blocks=tuple(blocks),
            )
            for plan_id, (plan_model, blocks) in plans.items()
        )

    async def update(
        self,
        session: AsyncSession,
        plan: domain.StudyPlan,
        *,
        expected_revision: int,
    ) -> bool:
        updated_plan_id = await session.scalar(
            sa.update(StudyPlanModel)
            .where(
                StudyPlanModel.id == plan.plan_id,
                StudyPlanModel.revision == expected_revision,
            )
            .values(self._plan_values(plan))
            .returning(StudyPlanModel.id)
        )
        if updated_plan_id is None:
            return False

        await session.execute(
            sa.delete(StudyPlanBlockModel).where(
                StudyPlanBlockModel.plan_id == plan.plan_id
            )
        )
        await session.execute(
            sa.delete(StudyPlanTodoModel).where(
                StudyPlanTodoModel.plan_id == plan.plan_id
            )
        )
        await self._insert_todos(session, plan)
        await self._insert_blocks(session, plan)
        return True

    async def delete(self, session: AsyncSession, plan_id: domain.PlanId) -> bool:
        deleted_plan_id = await session.scalar(
            sa.delete(StudyPlanModel)
            .where(StudyPlanModel.id == plan_id)
            .returning(StudyPlanModel.id)
        )
        return deleted_plan_id is not None

    async def resolve_study_block_catalog(
        self,
        session: AsyncSession,
        *,
        block_id: domain.PlanBlockId,
        student_id: domain.StudentId,
        started_at: datetime,
    ) -> domain.CatalogId | None:
        catalog_id = await session.scalar(
            sa.select(StudyPlanLearningBlockModel.catalog_id)
            .join(
                StudyPlanBlockModel,
                StudyPlanBlockModel.id == StudyPlanLearningBlockModel.block_id,
            )
            .join(StudyPlanModel, StudyPlanModel.id == StudyPlanBlockModel.plan_id)
            .where(
                StudyPlanBlockModel.id == block_id,
                StudyPlanModel.student_id == student_id,
                StudyPlanBlockModel.starts_at <= started_at,
                StudyPlanBlockModel.ends_at > started_at,
            )
            .with_for_update(read=True, key_share=True)
        )
        return domain.CatalogId(catalog_id) if catalog_id is not None else None

    async def _insert_blocks(
        self, session: AsyncSession, plan: domain.StudyPlan
    ) -> None:
        block_values: list[dict[Any, Any]] = [
            {
                StudyPlanBlockModel.id: block.block_id,
                StudyPlanBlockModel.plan_id: plan.plan_id,
                StudyPlanBlockModel.starts_at: block.starts_at,
                StudyPlanBlockModel.ends_at: block.ends_at,
                StudyPlanBlockModel.kind: block.kind,
                StudyPlanBlockModel.note: block.note,
            }
            for block in plan.blocks
        ]
        if block_values:
            await session.execute(sa.insert(StudyPlanBlockModel).values(block_values))

        activity_values: list[dict[Any, Any]] = [
            {
                StudyPlanActivityBlockModel.block_id: block.block_id,
                StudyPlanActivityBlockModel.activity_type: block.activity_type,
            }
            for block in plan.blocks
            if isinstance(block, domain.ActivityBlock)
        ]
        if activity_values:
            await session.execute(
                sa.insert(StudyPlanActivityBlockModel).values(activity_values)
            )

        learning_values: list[dict[Any, Any]] = [
            {
                StudyPlanLearningBlockModel.block_id: block.block_id,
                StudyPlanLearningBlockModel.catalog_id: block.catalog_id,
            }
            for block in plan.blocks
            if isinstance(
                block,
                (
                    domain.StudyBlock,
                    domain.ReviewBlock,
                    domain.VideoBlock,
                    domain.QuestionsBlock,
                ),
            )
        ]
        if learning_values:
            await session.execute(
                sa.insert(StudyPlanLearningBlockModel).values(learning_values)
            )

        material_values: list[dict[Any, Any]] = [
            {
                StudyPlanMaterialBlockModel.block_id: block.block_id,
                StudyPlanMaterialBlockModel.material: block.material,
            }
            for block in plan.blocks
            if isinstance(block, (domain.StudyBlock, domain.ReviewBlock))
        ]
        if material_values:
            await session.execute(
                sa.insert(StudyPlanMaterialBlockModel).values(material_values)
            )

        material_resource_values: list[dict[Any, Any]] = [
            {
                StudyPlanMaterialResourceModel.block_id: block.block_id,
                StudyPlanMaterialResourceModel.resource_id: resource_id,
            }
            for block in plan.blocks
            if isinstance(block, (domain.StudyBlock, domain.ReviewBlock))
            for resource_id in block.resource_ids
        ]
        if material_resource_values:
            await session.execute(
                sa.insert(StudyPlanMaterialResourceModel).values(
                    material_resource_values
                )
            )

        video_instructor_values: list[dict[Any, Any]] = [
            {
                StudyPlanVideoInstructorModel.block_id: block.block_id,
                StudyPlanVideoInstructorModel.instructor_id: instructor_id,
            }
            for block in plan.blocks
            if isinstance(block, domain.VideoBlock)
            for instructor_id in block.instructor_ids
        ]
        if video_instructor_values:
            await session.execute(
                sa.insert(StudyPlanVideoInstructorModel).values(video_instructor_values)
            )

        question_values: list[dict[Any, Any]] = [
            {
                StudyPlanQuestionBlockModel.block_id: block.block_id,
                StudyPlanQuestionBlockModel.question_type: block.question_type,
                StudyPlanQuestionBlockModel.question_mode: block.question_mode,
                StudyPlanQuestionBlockModel.question_origin: block.question_origin,
                StudyPlanQuestionBlockModel.question_count: block.question_count,
            }
            for block in plan.blocks
            if isinstance(block, domain.QuestionsBlock)
        ]
        if question_values:
            await session.execute(
                sa.insert(StudyPlanQuestionBlockModel).values(question_values)
            )

        question_resource_values: list[dict[Any, Any]] = [
            {
                StudyPlanQuestionResourceModel.block_id: block.block_id,
                StudyPlanQuestionResourceModel.resource_id: resource_id,
            }
            for block in plan.blocks
            if isinstance(block, domain.QuestionsBlock)
            for resource_id in block.resource_ids
        ]
        if question_resource_values:
            await session.execute(
                sa.insert(StudyPlanQuestionResourceModel).values(
                    question_resource_values
                )
            )

    @staticmethod
    async def _insert_todos(session: AsyncSession, plan: domain.StudyPlan) -> None:
        values: list[dict[Any, Any]] = [
            {
                StudyPlanTodoModel.id: todo.todo_id,
                StudyPlanTodoModel.plan_id: plan.plan_id,
                StudyPlanTodoModel.kind: todo.kind,
                StudyPlanTodoModel.scheduled_at: todo.scheduled_at,
                StudyPlanTodoModel.text: (
                    todo.text if isinstance(todo, domain.OtherTodo) else None
                ),
                StudyPlanTodoModel.position: position,
            }
            for position, todo in enumerate(plan.todos)
        ]
        if values:
            await session.execute(sa.insert(StudyPlanTodoModel).values(values))

    @staticmethod
    def _plan_values(plan: domain.StudyPlan) -> dict[object, object]:
        return {
            StudyPlanModel.id: plan.plan_id,
            StudyPlanModel.student_id: plan.student_id,
            StudyPlanModel.source: plan.source,
            StudyPlanModel.creator_id: plan.creator_id,
            StudyPlanModel.plan_date: plan.plan_date,
            StudyPlanModel.revision: plan.revision,
            StudyPlanModel.created_at: plan.created_at,
            StudyPlanModel.updated_at: plan.updated_at,
        }

    async def _domain(
        self, session: AsyncSession, model: StudyPlanModel
    ) -> domain.StudyPlan:
        todo_models = (
            await session.scalars(
                sa.select(StudyPlanTodoModel)
                .where(StudyPlanTodoModel.plan_id == model.id)
                .order_by(StudyPlanTodoModel.position)
            )
        ).all()
        todos: list[domain.PlanTodo] = []
        for todo in todo_models:
            if todo.kind is domain.TodoKind.WAKE_UP:
                if todo.scheduled_at is None:
                    raise domain.InvalidStudyPlan("wake-up todo detail is invalid")
                todos.append(
                    domain.WakeUpTodo(
                        todo_id=domain.PlanTodoId(todo.id),
                        scheduled_at=todo.scheduled_at,
                    )
                )
            elif todo.kind is domain.TodoKind.SLEEP:
                if todo.scheduled_at is None:
                    raise domain.InvalidStudyPlan("sleep todo detail is invalid")
                todos.append(
                    domain.SleepTodo(
                        todo_id=domain.PlanTodoId(todo.id),
                        scheduled_at=todo.scheduled_at,
                    )
                )
            else:
                if todo.text is None:
                    raise domain.InvalidStudyPlan("other todo detail is invalid")
                todos.append(
                    domain.OtherTodo(
                        todo_id=domain.PlanTodoId(todo.id),
                        text=todo.text,
                        scheduled_at=todo.scheduled_at,
                    )
                )

        block_models = (
            await session.scalars(
                sa.select(StudyPlanBlockModel)
                .where(StudyPlanBlockModel.plan_id == model.id)
                .order_by(StudyPlanBlockModel.starts_at)
            )
        ).all()
        block_ids = tuple(block.id for block in block_models)
        activity_models = (
            await session.scalars(
                sa.select(StudyPlanActivityBlockModel).where(
                    StudyPlanActivityBlockModel.block_id.in_(block_ids)
                )
            )
        ).all()
        learning_models = (
            await session.scalars(
                sa.select(StudyPlanLearningBlockModel).where(
                    StudyPlanLearningBlockModel.block_id.in_(block_ids)
                )
            )
        ).all()
        material_models = (
            await session.scalars(
                sa.select(StudyPlanMaterialBlockModel).where(
                    StudyPlanMaterialBlockModel.block_id.in_(block_ids)
                )
            )
        ).all()
        question_models = (
            await session.scalars(
                sa.select(StudyPlanQuestionBlockModel).where(
                    StudyPlanQuestionBlockModel.block_id.in_(block_ids)
                )
            )
        ).all()
        material_resource_rows = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanMaterialResourceModel.block_id,
                        StudyPlanMaterialResourceModel.resource_id,
                    )
                    .where(StudyPlanMaterialResourceModel.block_id.in_(block_ids))
                    .order_by(
                        StudyPlanMaterialResourceModel.block_id,
                        StudyPlanMaterialResourceModel.resource_id,
                    )
                )
            )
            .tuples()
            .all()
        )
        video_instructor_rows = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanVideoInstructorModel.block_id,
                        StudyPlanVideoInstructorModel.instructor_id,
                    )
                    .where(StudyPlanVideoInstructorModel.block_id.in_(block_ids))
                    .order_by(
                        StudyPlanVideoInstructorModel.block_id,
                        StudyPlanVideoInstructorModel.instructor_id,
                    )
                )
            )
            .tuples()
            .all()
        )
        question_resource_rows = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanQuestionResourceModel.block_id,
                        StudyPlanQuestionResourceModel.resource_id,
                    )
                    .where(StudyPlanQuestionResourceModel.block_id.in_(block_ids))
                    .order_by(
                        StudyPlanQuestionResourceModel.block_id,
                        StudyPlanQuestionResourceModel.resource_id,
                    )
                )
            )
            .tuples()
            .all()
        )

        activities = {item.block_id: item for item in activity_models}
        learning = {item.block_id: item for item in learning_models}
        materials = {item.block_id: item for item in material_models}
        questions = {item.block_id: item for item in question_models}
        material_resources: dict[domain.PlanBlockId, list[domain.ResourceId]] = {
            block_id: [] for block_id in block_ids
        }
        for block_id, resource_id in material_resource_rows:
            material_resources[domain.PlanBlockId(block_id)].append(
                domain.ResourceId(resource_id)
            )
        video_instructors: dict[domain.PlanBlockId, list[domain.InstructorId]] = {
            block_id: [] for block_id in block_ids
        }
        for block_id, instructor_id in video_instructor_rows:
            video_instructors[domain.PlanBlockId(block_id)].append(
                domain.InstructorId(instructor_id)
            )
        question_resources: dict[domain.PlanBlockId, list[domain.ResourceId]] = {
            block_id: [] for block_id in block_ids
        }
        for block_id, resource_id in question_resource_rows:
            question_resources[domain.PlanBlockId(block_id)].append(
                domain.ResourceId(resource_id)
            )
        blocks: list[domain.PlanBlock] = []
        for block in block_models:
            activity = activities.get(block.id)
            learning_block = learning.get(block.id)
            material = materials.get(block.id)
            question = questions.get(block.id)
            if block.kind is domain.BlockKind.ACTIVITY:
                if activity is None:
                    raise domain.InvalidStudyPlan("activity block detail is invalid")
                blocks.append(
                    domain.ActivityBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        activity_type=activity.activity_type,
                        note=block.note,
                    )
                )
            elif block.kind in (domain.BlockKind.STUDY, domain.BlockKind.REVIEW):
                if learning_block is None or material is None:
                    raise domain.InvalidStudyPlan("material block detail is invalid")
                block_type = (
                    domain.StudyBlock
                    if block.kind is domain.BlockKind.STUDY
                    else domain.ReviewBlock
                )
                blocks.append(
                    block_type(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        catalog_id=domain.CatalogId(learning_block.catalog_id),
                        material=material.material,
                        resource_ids=tuple(material_resources[block.id]),
                        note=block.note,
                    )
                )
            elif block.kind is domain.BlockKind.VIDEO:
                if learning_block is None:
                    raise domain.InvalidStudyPlan("video block detail is invalid")
                blocks.append(
                    domain.VideoBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        catalog_id=domain.CatalogId(learning_block.catalog_id),
                        instructor_ids=tuple(video_instructors[block.id]),
                        note=block.note,
                    )
                )
            elif block.kind is domain.BlockKind.QUESTIONS:
                if learning_block is None or question is None:
                    raise domain.InvalidStudyPlan("question block detail is invalid")
                blocks.append(
                    domain.QuestionsBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        catalog_id=domain.CatalogId(learning_block.catalog_id),
                        question_type=question.question_type,
                        question_mode=question.question_mode,
                        question_origin=question.question_origin,
                        question_count=question.question_count,
                        resource_ids=tuple(question_resources[block.id]),
                        note=block.note,
                    )
                )
            else:
                blocks.append(
                    domain.QuestionReportBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        note=block.note,
                    )
                )

        return domain.StudyPlan.rehydrate(
            plan_id=domain.PlanId(model.id),
            student_id=domain.StudentId(model.student_id),
            source=model.source,
            creator_id=domain.CreatorId(model.creator_id),
            plan_date=model.plan_date,
            todos=tuple(todos),
            blocks=tuple(blocks),
            revision=model.revision,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
