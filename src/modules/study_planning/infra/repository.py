from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import (
    StudyPlanActivityBlockModel,
    StudyPlanActivityBlockReportModel,
    StudyPlanBlockModel,
    StudyPlanLearningBlockModel,
    StudyPlanLearningBlockReportModel,
    StudyPlanMaterialBlockModel,
    StudyPlanMaterialResourceModel,
    StudyPlanModel,
    StudyPlanQuestionBlockModel,
    StudyPlanQuestionReportBlockModel,
    StudyPlanQuestionResourceModel,
    StudyPlanQuestionResultModel,
    StudyPlanTodoModel,
    StudyPlanTodoReportModel,
    StudyPlanVideoInstructorModel,
)


@dataclass(frozen=True, kw_only=True)
class PlanSummaryBlockRecord:
    starts_at: datetime
    ends_at: datetime
    kind: domain.BlockKind
    activity_type: domain.ActivityType | None
    catalog_id: domain.CatalogId | None


@dataclass(frozen=True, kw_only=True)
class PlanSummaryRecord:
    plan_id: domain.PlanId
    plan_date: date
    source: domain.PlanSource
    blocks: tuple[PlanSummaryBlockRecord, ...]


@dataclass(frozen=True, kw_only=True)
class ReportTargetRecord:
    student_id: domain.StudentId
    plan_date: date
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    questions_block_id: domain.PlanBlockId | None = None


@dataclass(frozen=True, kw_only=True)
class CompletionReportRecord:
    completed: bool
    note: str | None
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class LearningReportRecord:
    note: str | None
    incomplete_reason: domain.LearningIncompleteReason | None
    incomplete_reason_other_note: str | None
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class QuestionResultRecord:
    actual_question_count: int
    wrong_question_count: int
    unanswered_question_count: int
    wrong_reason: domain.QuestionOutcomeReason | None
    unanswered_reason: domain.QuestionOutcomeReason | None
    wrong_reason_other_note: str | None
    unanswered_reason_other_note: str | None
    note: str | None
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class PlanDetailRootRecord:
    plan_id: domain.PlanId
    student_id: domain.StudentId
    source: domain.PlanSource
    creator_id: domain.CreatorId
    plan_date: date
    revision: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class PlanDetailTodoRecord:
    todo_id: domain.PlanTodoId
    kind: domain.TodoKind
    scheduled_at: datetime | None
    text: str | None
    report: CompletionReportRecord | None


@dataclass(frozen=True, kw_only=True)
class PlanDetailBlockRecord:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    kind: domain.BlockKind
    note: str | None
    activity_type: domain.ActivityType | None
    catalog_id: domain.CatalogId | None
    material: domain.StudyMaterial | None
    question_type: domain.QuestionType | None
    question_mode: domain.QuestionMode | None
    question_origin: domain.QuestionOrigin | None
    suggested_question_count: int | None
    questions_block_id: domain.PlanBlockId | None
    resource_ids: tuple[domain.ResourceId, ...]
    instructor_ids: tuple[domain.InstructorId, ...]
    activity_report: CompletionReportRecord | None
    learning_report: LearningReportRecord | None
    question_result: QuestionResultRecord | None


@dataclass(frozen=True, kw_only=True)
class PlanDetailRecord:
    root: PlanDetailRootRecord
    todos: tuple[PlanDetailTodoRecord, ...]
    blocks: tuple[PlanDetailBlockRecord, ...]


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

    async def get_detail_root(
        self,
        session: AsyncSession,
        plan_id: domain.PlanId,
    ) -> PlanDetailRootRecord | None:
        model = await session.scalar(
            sa.select(StudyPlanModel).where(StudyPlanModel.id == plan_id)
        )
        if model is None:
            return None
        return PlanDetailRootRecord(
            plan_id=model.id,
            student_id=model.student_id,
            source=model.source,
            creator_id=model.creator_id,
            plan_date=model.plan_date,
            revision=model.revision,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )

    async def get_detail(
        self,
        session: AsyncSession,
        root: PlanDetailRootRecord,
    ) -> PlanDetailRecord:
        todos = await self._detail_todos(session, root.plan_id)
        blocks = await self._detail_blocks(session, root.plan_id)
        return PlanDetailRecord(root=root, todos=todos, blocks=blocks)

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
                        sa.Nullable(StudyPlanActivityBlockModel.activity_type),
                        sa.Nullable(StudyPlanLearningBlockModel.catalog_id),
                    )
                    .outerjoin(
                        StudyPlanBlockModel,
                        StudyPlanBlockModel.plan_id == StudyPlanModel.id,
                    )
                    .outerjoin(
                        StudyPlanActivityBlockModel,
                        StudyPlanActivityBlockModel.block_id == StudyPlanBlockModel.id,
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

        for plan_model, starts_at, ends_at, kind, activity_type, catalog_id in rows:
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
                    activity_type=activity_type,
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
                StudyPlanQuestionBlockModel.suggested_question_count: (
                    block.suggested_question_count
                ),
            }
            for block in plan.blocks
            if isinstance(block, domain.QuestionsBlock)
        ]
        if question_values:
            await session.execute(
                sa.insert(StudyPlanQuestionBlockModel).values(question_values)
            )

        question_report_values: list[dict[Any, Any]] = [
            {
                StudyPlanQuestionReportBlockModel.block_id: block.block_id,
                StudyPlanQuestionReportBlockModel.questions_block_id: (
                    block.questions_block_id
                ),
            }
            for block in plan.blocks
            if isinstance(block, domain.QuestionReportBlock)
        ]
        if question_report_values:
            await session.execute(
                sa.insert(StudyPlanQuestionReportBlockModel).values(
                    question_report_values
                )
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

    @staticmethod
    async def _detail_todos(
        session: AsyncSession, plan_id: domain.PlanId
    ) -> tuple[PlanDetailTodoRecord, ...]:
        rows = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanTodoModel,
                        sa.Nullable(StudyPlanTodoReportModel.completed),
                        sa.Nullable(StudyPlanTodoReportModel.note),
                        sa.Nullable(StudyPlanTodoReportModel.updated_at),
                    )
                    .outerjoin(
                        StudyPlanTodoReportModel,
                        StudyPlanTodoReportModel.todo_id == StudyPlanTodoModel.id,
                    )
                    .where(StudyPlanTodoModel.plan_id == plan_id)
                    .order_by(StudyPlanTodoModel.position)
                )
            )
            .tuples()
            .all()
        )
        todos: list[PlanDetailTodoRecord] = []
        for todo, completed, report_note, report_updated_at in rows:
            report: CompletionReportRecord | None = None
            if report_updated_at is not None:
                if completed is None:
                    raise domain.InvalidStudyPlan("todo report detail is invalid")
                report = CompletionReportRecord(
                    completed=completed,
                    note=report_note,
                    updated_at=report_updated_at,
                )
            todos.append(
                PlanDetailTodoRecord(
                    todo_id=todo.id,
                    kind=todo.kind,
                    scheduled_at=todo.scheduled_at,
                    text=todo.text,
                    report=report,
                )
            )
        return tuple(todos)

    @staticmethod
    async def _detail_blocks(
        session: AsyncSession, plan_id: domain.PlanId
    ) -> tuple[PlanDetailBlockRecord, ...]:
        rows = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanBlockModel,
                        sa.Nullable(StudyPlanActivityBlockModel.activity_type),
                        sa.Nullable(StudyPlanLearningBlockModel.catalog_id),
                        sa.Nullable(StudyPlanMaterialBlockModel.material),
                        sa.Nullable(StudyPlanQuestionBlockModel.question_type),
                        sa.Nullable(StudyPlanQuestionBlockModel.question_mode),
                        sa.Nullable(StudyPlanQuestionBlockModel.question_origin),
                        sa.Nullable(
                            StudyPlanQuestionBlockModel.suggested_question_count
                        ),
                        sa.Nullable(
                            StudyPlanQuestionReportBlockModel.questions_block_id
                        ),
                        sa.Nullable(StudyPlanActivityBlockReportModel.completed),
                        sa.Nullable(StudyPlanActivityBlockReportModel.note),
                        sa.Nullable(StudyPlanActivityBlockReportModel.updated_at),
                        sa.Nullable(StudyPlanLearningBlockReportModel.note),
                        sa.Nullable(
                            StudyPlanLearningBlockReportModel.incomplete_reason
                        ),
                        sa.Nullable(
                            StudyPlanLearningBlockReportModel.incomplete_reason_other_note
                        ),
                        sa.Nullable(StudyPlanLearningBlockReportModel.updated_at),
                        sa.Nullable(
                            StudyPlanQuestionResultModel.actual_question_count
                        ),
                        sa.Nullable(
                            StudyPlanQuestionResultModel.wrong_question_count
                        ),
                        sa.Nullable(
                            StudyPlanQuestionResultModel.unanswered_question_count
                        ),
                        sa.Nullable(StudyPlanQuestionResultModel.wrong_reason),
                        sa.Nullable(StudyPlanQuestionResultModel.unanswered_reason),
                        sa.Nullable(
                            StudyPlanQuestionResultModel.wrong_reason_other_note
                        ),
                        sa.Nullable(
                            StudyPlanQuestionResultModel.unanswered_reason_other_note
                        ),
                        sa.Nullable(StudyPlanQuestionResultModel.note),
                        sa.Nullable(StudyPlanQuestionResultModel.updated_at),
                    )
                    .outerjoin(
                        StudyPlanActivityBlockModel,
                        sa.and_(
                            StudyPlanBlockModel.kind == domain.BlockKind.ACTIVITY,
                            StudyPlanActivityBlockModel.block_id
                            == StudyPlanBlockModel.id,
                        ),
                    )
                    .outerjoin(
                        StudyPlanLearningBlockModel,
                        sa.and_(
                            StudyPlanBlockModel.kind.in_(
                                (
                                    domain.BlockKind.STUDY,
                                    domain.BlockKind.REVIEW,
                                    domain.BlockKind.VIDEO,
                                    domain.BlockKind.QUESTIONS,
                                )
                            ),
                            StudyPlanLearningBlockModel.block_id
                            == StudyPlanBlockModel.id,
                        ),
                    )
                    .outerjoin(
                        StudyPlanMaterialBlockModel,
                        sa.and_(
                            StudyPlanBlockModel.kind.in_(
                                (domain.BlockKind.STUDY, domain.BlockKind.REVIEW)
                            ),
                            StudyPlanMaterialBlockModel.block_id
                            == StudyPlanBlockModel.id,
                        ),
                    )
                    .outerjoin(
                        StudyPlanQuestionBlockModel,
                        sa.and_(
                            StudyPlanBlockModel.kind == domain.BlockKind.QUESTIONS,
                            StudyPlanQuestionBlockModel.block_id
                            == StudyPlanBlockModel.id,
                        ),
                    )
                    .outerjoin(
                        StudyPlanQuestionReportBlockModel,
                        sa.and_(
                            StudyPlanBlockModel.kind
                            == domain.BlockKind.QUESTION_REPORT,
                            StudyPlanQuestionReportBlockModel.block_id
                            == StudyPlanBlockModel.id,
                        ),
                    )
                    .outerjoin(
                        StudyPlanActivityBlockReportModel,
                        StudyPlanActivityBlockReportModel.block_id
                        == StudyPlanActivityBlockModel.block_id,
                    )
                    .outerjoin(
                        StudyPlanLearningBlockReportModel,
                        StudyPlanLearningBlockReportModel.block_id
                        == StudyPlanLearningBlockModel.block_id,
                    )
                    .outerjoin(
                        StudyPlanQuestionResultModel,
                        StudyPlanQuestionResultModel.report_block_id
                        == StudyPlanQuestionReportBlockModel.block_id,
                    )
                    .where(StudyPlanBlockModel.plan_id == plan_id)
                    .order_by(StudyPlanBlockModel.starts_at)
                )
            )
            .tuples()
            .all()
        )
        block_ids = tuple(row[0].id for row in rows)
        material_resources: dict[domain.PlanBlockId, list[domain.ResourceId]] = {
            block_id: [] for block_id in block_ids
        }
        video_instructors: dict[domain.PlanBlockId, list[domain.InstructorId]] = {
            block_id: [] for block_id in block_ids
        }
        question_resources: dict[domain.PlanBlockId, list[domain.ResourceId]] = {
            block_id: [] for block_id in block_ids
        }
        if block_ids:
            selection_rows: Sequence[tuple[UUID, UUID, str]] = (
                (
                    await session.execute(
                        sa.union_all(
                            sa.select(
                                StudyPlanMaterialResourceModel.block_id.label(
                                    "block_id"
                                ),
                                StudyPlanMaterialResourceModel.resource_id.label(
                                    "selection_id"
                                ),
                                sa.literal("MATERIAL_RESOURCE").label(
                                    "selection_kind"
                                ),
                            ).where(
                                StudyPlanMaterialResourceModel.block_id.in_(block_ids)
                            ),
                            sa.select(
                                StudyPlanVideoInstructorModel.block_id.label("block_id"),
                                StudyPlanVideoInstructorModel.instructor_id.label(
                                    "selection_id"
                                ),
                                sa.literal("VIDEO_INSTRUCTOR").label(
                                    "selection_kind"
                                ),
                            ).where(
                                StudyPlanVideoInstructorModel.block_id.in_(block_ids)
                            ),
                            sa.select(
                                StudyPlanQuestionResourceModel.block_id.label("block_id"),
                                StudyPlanQuestionResourceModel.resource_id.label(
                                    "selection_id"
                                ),
                                sa.literal("QUESTION_RESOURCE").label(
                                    "selection_kind"
                                ),
                            ).where(
                                StudyPlanQuestionResourceModel.block_id.in_(block_ids)
                            ),
                        ).order_by("block_id", "selection_kind", "selection_id")
                    )
                )
                .tuples()
                .all()
            )
            for block_id, selection_id, selection_kind in selection_rows:
                typed_block_id = domain.PlanBlockId(block_id)
                if selection_kind == "MATERIAL_RESOURCE":
                    material_resources[typed_block_id].append(
                        domain.ResourceId(selection_id)
                    )
                elif selection_kind == "VIDEO_INSTRUCTOR":
                    video_instructors[typed_block_id].append(
                        domain.InstructorId(selection_id)
                    )
                elif selection_kind == "QUESTION_RESOURCE":
                    question_resources[typed_block_id].append(
                        domain.ResourceId(selection_id)
                    )
                else:
                    raise domain.InvalidStudyPlan("block selection detail is invalid")

        blocks: list[PlanDetailBlockRecord] = []
        for row in rows:
            (
                block,
                activity_type,
                catalog_id,
                material,
                question_type,
                question_mode,
                question_origin,
                suggested_question_count,
                questions_block_id,
                activity_completed,
                activity_report_note,
                activity_report_updated_at,
                learning_report_note,
                incomplete_reason,
                incomplete_reason_other_note,
                learning_report_updated_at,
                actual_question_count,
                wrong_question_count,
                unanswered_question_count,
                wrong_reason,
                unanswered_reason,
                wrong_reason_other_note,
                unanswered_reason_other_note,
                question_result_note,
                question_result_updated_at,
            ) = row
            activity_report: CompletionReportRecord | None = None
            if activity_report_updated_at is not None:
                if activity_completed is None:
                    raise domain.InvalidStudyPlan("activity report detail is invalid")
                activity_report = CompletionReportRecord(
                    completed=activity_completed,
                    note=activity_report_note,
                    updated_at=activity_report_updated_at,
                )
            learning_report: LearningReportRecord | None = None
            if learning_report_updated_at is not None:
                learning_report = LearningReportRecord(
                    note=learning_report_note,
                    incomplete_reason=incomplete_reason,
                    incomplete_reason_other_note=incomplete_reason_other_note,
                    updated_at=learning_report_updated_at,
                )
            question_result: QuestionResultRecord | None = None
            if question_result_updated_at is not None:
                if (
                    actual_question_count is None
                    or wrong_question_count is None
                    or unanswered_question_count is None
                ):
                    raise domain.InvalidStudyPlan("question result detail is invalid")
                question_result = QuestionResultRecord(
                    actual_question_count=actual_question_count,
                    wrong_question_count=wrong_question_count,
                    unanswered_question_count=unanswered_question_count,
                    wrong_reason=wrong_reason,
                    unanswered_reason=unanswered_reason,
                    wrong_reason_other_note=wrong_reason_other_note,
                    unanswered_reason_other_note=unanswered_reason_other_note,
                    note=question_result_note,
                    updated_at=question_result_updated_at,
                )
            blocks.append(
                PlanDetailBlockRecord(
                    block_id=block.id,
                    starts_at=block.starts_at,
                    ends_at=block.ends_at,
                    kind=block.kind,
                    note=block.note,
                    activity_type=activity_type,
                    catalog_id=catalog_id,
                    material=material,
                    question_type=question_type,
                    question_mode=question_mode,
                    question_origin=question_origin,
                    suggested_question_count=suggested_question_count,
                    questions_block_id=questions_block_id,
                    resource_ids=(
                        tuple(question_resources[block.id])
                        if block.kind is domain.BlockKind.QUESTIONS
                        else tuple(material_resources[block.id])
                    ),
                    instructor_ids=tuple(video_instructors[block.id]),
                    activity_report=activity_report,
                    learning_report=learning_report,
                    question_result=question_result,
                )
            )
        return tuple(blocks)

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
        question_report_models = (
            await session.scalars(
                sa.select(StudyPlanQuestionReportBlockModel).where(
                    StudyPlanQuestionReportBlockModel.block_id.in_(block_ids)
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
        question_reports = {item.block_id: item for item in question_report_models}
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
                        suggested_question_count=(question.suggested_question_count),
                        resource_ids=tuple(question_resources[block.id]),
                        note=block.note,
                    )
                )
            else:
                question_report = question_reports.get(block.id)
                if question_report is None:
                    raise domain.InvalidStudyPlan(
                        "question report block detail is invalid"
                    )
                blocks.append(
                    domain.QuestionReportBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        questions_block_id=domain.PlanBlockId(
                            question_report.questions_block_id
                        ),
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


class StudyPlanReportRepo:
    async def get_todo_target(
        self, session: AsyncSession, todo_id: domain.PlanTodoId
    ) -> ReportTargetRecord | None:
        row = (
            (
                await session.execute(
                    sa.select(StudyPlanModel.student_id, StudyPlanModel.plan_date)
                    .join(
                        StudyPlanTodoModel,
                        StudyPlanTodoModel.plan_id == StudyPlanModel.id,
                    )
                    .where(StudyPlanTodoModel.id == todo_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        student_id, plan_date = row
        return ReportTargetRecord(student_id=student_id, plan_date=plan_date)

    async def get_activity_target(
        self, session: AsyncSession, block_id: domain.PlanBlockId
    ) -> ReportTargetRecord | None:
        row = (
            (
                await session.execute(
                    sa.select(StudyPlanModel.student_id, StudyPlanModel.plan_date)
                    .join(
                        StudyPlanBlockModel,
                        StudyPlanBlockModel.plan_id == StudyPlanModel.id,
                    )
                    .join(
                        StudyPlanActivityBlockModel,
                        StudyPlanActivityBlockModel.block_id == StudyPlanBlockModel.id,
                    )
                    .where(StudyPlanBlockModel.id == block_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        student_id, plan_date = row
        return ReportTargetRecord(student_id=student_id, plan_date=plan_date)

    async def get_learning_target(
        self, session: AsyncSession, block_id: domain.PlanBlockId
    ) -> ReportTargetRecord | None:
        row = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanModel.student_id,
                        StudyPlanModel.plan_date,
                        StudyPlanBlockModel.starts_at,
                        StudyPlanBlockModel.ends_at,
                    )
                    .join(
                        StudyPlanBlockModel,
                        StudyPlanBlockModel.plan_id == StudyPlanModel.id,
                    )
                    .join(
                        StudyPlanLearningBlockModel,
                        StudyPlanLearningBlockModel.block_id == StudyPlanBlockModel.id,
                    )
                    .where(StudyPlanBlockModel.id == block_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        student_id, plan_date, starts_at, ends_at = row
        return ReportTargetRecord(
            student_id=student_id,
            plan_date=plan_date,
            starts_at=starts_at,
            ends_at=ends_at,
        )

    async def get_question_report_target(
        self, session: AsyncSession, block_id: domain.PlanBlockId
    ) -> ReportTargetRecord | None:
        row = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanModel.student_id,
                        StudyPlanModel.plan_date,
                        StudyPlanQuestionReportBlockModel.questions_block_id,
                    )
                    .join(
                        StudyPlanBlockModel,
                        StudyPlanBlockModel.plan_id == StudyPlanModel.id,
                    )
                    .join(
                        StudyPlanQuestionReportBlockModel,
                        StudyPlanQuestionReportBlockModel.block_id
                        == StudyPlanBlockModel.id,
                    )
                    .where(StudyPlanBlockModel.id == block_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        student_id, plan_date, questions_block_id = row
        return ReportTargetRecord(
            student_id=student_id,
            plan_date=plan_date,
            questions_block_id=questions_block_id,
        )

    async def upsert_todo(
        self, session: AsyncSession, report: domain.TodoReport
    ) -> None:
        statement = pg_insert(StudyPlanTodoReportModel).values(
            {
                StudyPlanTodoReportModel.todo_id: report.todo_id,
                StudyPlanTodoReportModel.completed: report.completed,
                StudyPlanTodoReportModel.note: report.note,
                StudyPlanTodoReportModel.created_at: report.updated_at,
                StudyPlanTodoReportModel.updated_at: report.updated_at,
            }
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[StudyPlanTodoReportModel.todo_id],
                set_={
                    StudyPlanTodoReportModel.completed: statement.excluded.completed,
                    StudyPlanTodoReportModel.note: statement.excluded.note,
                    StudyPlanTodoReportModel.updated_at: statement.excluded.updated_at,
                },
            )
        )

    async def upsert_activity(
        self, session: AsyncSession, report: domain.ActivityBlockReport
    ) -> None:
        statement = pg_insert(StudyPlanActivityBlockReportModel).values(
            {
                StudyPlanActivityBlockReportModel.block_id: report.block_id,
                StudyPlanActivityBlockReportModel.completed: report.completed,
                StudyPlanActivityBlockReportModel.note: report.note,
                StudyPlanActivityBlockReportModel.created_at: report.updated_at,
                StudyPlanActivityBlockReportModel.updated_at: report.updated_at,
            }
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[StudyPlanActivityBlockReportModel.block_id],
                set_={
                    StudyPlanActivityBlockReportModel.completed: statement.excluded.completed,
                    StudyPlanActivityBlockReportModel.note: statement.excluded.note,
                    StudyPlanActivityBlockReportModel.updated_at: statement.excluded.updated_at,
                },
            )
        )

    async def upsert_learning(
        self, session: AsyncSession, report: domain.LearningBlockReport
    ) -> None:
        statement = pg_insert(StudyPlanLearningBlockReportModel).values(
            {
                StudyPlanLearningBlockReportModel.block_id: report.block_id,
                StudyPlanLearningBlockReportModel.note: report.note,
                StudyPlanLearningBlockReportModel.incomplete_reason: report.incomplete_reason,
                StudyPlanLearningBlockReportModel.incomplete_reason_other_note: (
                    report.incomplete_reason_other_note
                ),
                StudyPlanLearningBlockReportModel.created_at: report.updated_at,
                StudyPlanLearningBlockReportModel.updated_at: report.updated_at,
            }
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[StudyPlanLearningBlockReportModel.block_id],
                set_={
                    StudyPlanLearningBlockReportModel.note: statement.excluded.note,
                    StudyPlanLearningBlockReportModel.incomplete_reason: (
                        statement.excluded.incomplete_reason
                    ),
                    StudyPlanLearningBlockReportModel.incomplete_reason_other_note: (
                        statement.excluded.incomplete_reason_other_note
                    ),
                    StudyPlanLearningBlockReportModel.updated_at: statement.excluded.updated_at,
                },
            )
        )

    async def upsert_question_result(
        self, session: AsyncSession, result: domain.QuestionResult
    ) -> None:
        statement = pg_insert(StudyPlanQuestionResultModel).values(
            {
                StudyPlanQuestionResultModel.report_block_id: result.report_block_id,
                StudyPlanQuestionResultModel.actual_question_count: result.actual_question_count,
                StudyPlanQuestionResultModel.wrong_question_count: result.wrong_question_count,
                StudyPlanQuestionResultModel.unanswered_question_count: (
                    result.unanswered_question_count
                ),
                StudyPlanQuestionResultModel.wrong_reason: result.wrong_reason,
                StudyPlanQuestionResultModel.unanswered_reason: result.unanswered_reason,
                StudyPlanQuestionResultModel.wrong_reason_other_note: (
                    result.wrong_reason_other_note
                ),
                StudyPlanQuestionResultModel.unanswered_reason_other_note: (
                    result.unanswered_reason_other_note
                ),
                StudyPlanQuestionResultModel.note: result.note,
                StudyPlanQuestionResultModel.created_at: result.updated_at,
                StudyPlanQuestionResultModel.updated_at: result.updated_at,
            }
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[StudyPlanQuestionResultModel.report_block_id],
                set_={
                    StudyPlanQuestionResultModel.actual_question_count: statement.excluded.actual_question_count,
                    StudyPlanQuestionResultModel.wrong_question_count: statement.excluded.wrong_question_count,
                    StudyPlanQuestionResultModel.unanswered_question_count: statement.excluded.unanswered_question_count,
                    StudyPlanQuestionResultModel.wrong_reason: statement.excluded.wrong_reason,
                    StudyPlanQuestionResultModel.unanswered_reason: statement.excluded.unanswered_reason,
                    StudyPlanQuestionResultModel.wrong_reason_other_note: statement.excluded.wrong_reason_other_note,
                    StudyPlanQuestionResultModel.unanswered_reason_other_note: statement.excluded.unanswered_reason_other_note,
                    StudyPlanQuestionResultModel.note: statement.excluded.note,
                    StudyPlanQuestionResultModel.updated_at: statement.excluded.updated_at,
                },
            )
        )
