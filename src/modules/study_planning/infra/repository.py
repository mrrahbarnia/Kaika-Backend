from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from .db_models import (
    StudyPlanActivityBlockModel,
    StudyPlanBlockModel,
    StudyPlanModel,
    StudyPlanStudyBlockModel,
)


class StudyPlanRepo:
    async def add(self, session: AsyncSession, plan: domain.StudyPlan) -> None:
        await session.execute(sa.insert(StudyPlanModel).values(self._plan_values(plan)))
        await self._insert_blocks(session, plan)

    async def get_by_id(
        self,
        session: AsyncSession,
        plan_id: domain.PlanId,
        *,
        db_lock: DBLock | None = None,
    ) -> domain.StudyPlan | None:
        statement = sa.select(StudyPlanModel).where(StudyPlanModel.id == plan_id)
        if db_lock is not None and db_lock.is_active:
            statement = statement.with_for_update(skip_locked=db_lock.skip_locked)
        model = await session.scalar(statement)
        return await self._domain(session, model) if model is not None else None

    async def list_for_date(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        plan_date: date,
    ) -> tuple[domain.StudyPlan, ...]:
        models = (
            await session.scalars(
                sa.select(StudyPlanModel)
                .where(
                    StudyPlanModel.student_id == student_id,
                    StudyPlanModel.plan_date == plan_date,
                )
                .order_by(StudyPlanModel.source)
            )
        ).all()
        return tuple([await self._domain(session, model) for model in models])

    async def update(self, session: AsyncSession, plan: domain.StudyPlan) -> None:
        await session.execute(
            sa.update(StudyPlanModel)
            .where(StudyPlanModel.id == plan.plan_id)
            .values(self._plan_values(plan))
        )
        await session.execute(
            sa.delete(StudyPlanBlockModel).where(
                StudyPlanBlockModel.plan_id == plan.plan_id
            )
        )
        await self._insert_blocks(session, plan)

    async def delete(self, session: AsyncSession, plan_id: domain.PlanId) -> None:
        await session.execute(
            sa.delete(StudyPlanModel).where(StudyPlanModel.id == plan_id)
        )

    async def resolve_study_block_catalog(
        self,
        session: AsyncSession,
        *,
        block_id: domain.PlanBlockId,
        student_id: domain.StudentId,
        started_at: datetime,
    ) -> domain.CatalogId | None:
        catalog_id = await session.scalar(
            sa.select(StudyPlanStudyBlockModel.catalog_id)
            .join(
                StudyPlanBlockModel,
                StudyPlanBlockModel.id == StudyPlanStudyBlockModel.block_id,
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
        return (
            domain.CatalogId(catalog_id) if catalog_id is not None else None
        )

    async def _insert_blocks(
        self, session: AsyncSession, plan: domain.StudyPlan
    ) -> None:
        await session.execute(
            sa.insert(StudyPlanBlockModel).values(
                [
                    {
                        StudyPlanBlockModel.id: block.block_id,
                        StudyPlanBlockModel.plan_id: plan.plan_id,
                        StudyPlanBlockModel.starts_at: block.starts_at,
                        StudyPlanBlockModel.ends_at: block.ends_at,
                        StudyPlanBlockModel.kind: block.kind,
                    }
                    for block in plan.blocks
                ]
            )
        )
        activity_values = [
            {
                StudyPlanActivityBlockModel.block_id: block.block_id,
                StudyPlanActivityBlockModel.activity_type: block.activity_type,
                StudyPlanActivityBlockModel.note: block.note,
            }
            for block in plan.blocks
            if isinstance(block, domain.ActivityBlock)
        ]
        if activity_values:
            await session.execute(
                sa.insert(StudyPlanActivityBlockModel).values(activity_values)
            )
        study_values = [
            {
                StudyPlanStudyBlockModel.block_id: block.block_id,
                StudyPlanStudyBlockModel.catalog_id: block.catalog_id,
                StudyPlanStudyBlockModel.study_method: block.study_method,
                StudyPlanStudyBlockModel.study_material: block.study_material,
                StudyPlanStudyBlockModel.question_type: block.question_type,
            }
            for block in plan.blocks
            if isinstance(block, domain.StudyBlock)
        ]
        if study_values:
            await session.execute(
                sa.insert(StudyPlanStudyBlockModel).values(study_values)
            )

    @staticmethod
    def _plan_values(plan: domain.StudyPlan) -> dict[object, object]:
        return {
            StudyPlanModel.id: plan.plan_id,
            StudyPlanModel.student_id: plan.student_id,
            StudyPlanModel.source: plan.source,
            StudyPlanModel.creator_id: plan.creator_id,
            StudyPlanModel.plan_date: plan.plan_date,
            StudyPlanModel.wake_at: plan.wake_at,
            StudyPlanModel.sleep_at: plan.sleep_at,
            StudyPlanModel.revision: plan.revision,
            StudyPlanModel.created_at: plan.created_at,
            StudyPlanModel.updated_at: plan.updated_at,
        }

    async def _domain(
        self, session: AsyncSession, model: StudyPlanModel
    ) -> domain.StudyPlan:
        block_rows = (
            await session.execute(
                sa.select(
                    StudyPlanBlockModel,
                    StudyPlanActivityBlockModel,
                    StudyPlanStudyBlockModel,
                )
                .outerjoin(
                    StudyPlanActivityBlockModel,
                    StudyPlanActivityBlockModel.block_id == StudyPlanBlockModel.id,
                )
                .outerjoin(
                    StudyPlanStudyBlockModel,
                    StudyPlanStudyBlockModel.block_id == StudyPlanBlockModel.id,
                )
                .where(StudyPlanBlockModel.plan_id == model.id)
                .order_by(StudyPlanBlockModel.starts_at)
            )
        ).all()
        blocks: list[domain.PlanBlock] = []
        for block, activity, study in block_rows:
            if block.kind is domain.BlockKind.ACTIVITY:
                if activity is None or study is not None:
                    raise domain.InvalidStudyPlan("activity block detail is invalid")
                blocks.append(
                    domain.ActivityBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        activity_type=activity.activity_type,
                        note=activity.note,
                    )
                )
            else:
                if study is None or activity is not None:
                    raise domain.InvalidStudyPlan("study block detail is invalid")
                blocks.append(
                    domain.StudyBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        catalog_id=domain.CatalogId(study.catalog_id),
                        study_method=study.study_method,
                        study_material=study.study_material,
                        question_type=study.question_type,
                    )
                )
        return domain.StudyPlan.rehydrate(
            plan_id=domain.PlanId(model.id),
            student_id=domain.StudentId(model.student_id),
            source=model.source,
            creator_id=domain.CreatorId(model.creator_id),
            plan_date=model.plan_date,
            wake_at=model.wake_at,
            sleep_at=model.sleep_at,
            blocks=tuple(blocks),
            revision=model.revision,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
