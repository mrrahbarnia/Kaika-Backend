from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any, TypeGuard
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import (
    StudyPlanActivityBlockReportModel,
    StudyPlanBlockModel,
    StudyPlanLearningBlockReportModel,
    StudyPlanModel,
    StudyPlanQuestionResultModel,
    StudyPlanTodoModel,
    StudyPlanTodoReportModel,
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


@dataclass(frozen=True, kw_only=True)
class _BlockDetails:
    note: str | None = None
    activity_type: domain.ActivityType | None = None
    catalog_id: domain.CatalogId | None = None
    material: domain.StudyMaterial | None = None
    question_type: domain.QuestionType | None = None
    question_mode: domain.QuestionMode | None = None
    question_origin: domain.QuestionOrigin | None = None
    suggested_question_count: int | None = None
    resource_ids: tuple[domain.ResourceId, ...] = ()
    instructor_ids: tuple[domain.InstructorId, ...] = ()


def _required_string(details: dict[str, object], key: str) -> str:
    value = details.get(key)
    if not isinstance(value, str):
        raise domain.InvalidStudyPlan("block details are invalid")
    return value


def _enum_value[E: StrEnum](
    details: dict[str, object], key: str, enum_type: type[E]
) -> E:
    try:
        return enum_type(_required_string(details, key))
    except ValueError as error:
        raise domain.InvalidStudyPlan("block details are invalid") from error


def _catalog_id(details: dict[str, object]) -> domain.CatalogId:
    try:
        return domain.CatalogId(UUID(_required_string(details, "catalog_id")))
    except ValueError as error:
        raise domain.InvalidStudyPlan("block catalog detail is invalid") from error


def _note(details: dict[str, object]) -> str | None:
    value = details.get("note")
    if value is not None and not isinstance(value, str):
        raise domain.InvalidStudyPlan("block note detail is invalid")
    return value


def _expect_keys(details: dict[str, object], keys: set[str]) -> None:
    if set(details) != keys:
        raise domain.InvalidStudyPlan("block detail shape is invalid")


def _is_string_list(value: object) -> TypeGuard[list[str]]:
    if not isinstance(value, list):
        return False
    values: list[object] = value  # # type: ignore
    return all(isinstance(item, str) for item in values)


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
        creator_id: domain.CreatorId,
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
                        sa.Nullable(StudyPlanBlockModel.details),
                    )
                    .outerjoin(
                        StudyPlanBlockModel,
                        StudyPlanBlockModel.plan_id == StudyPlanModel.id,
                    )
                    .where(
                        StudyPlanModel.student_id == student_id,
                        StudyPlanModel.creator_id == creator_id,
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

        for plan_model, starts_at, ends_at, kind, details in rows:
            _, blocks = plans.setdefault(plan_model.id, (plan_model, []))
            if starts_at is None:
                continue
            if ends_at is None or kind is None or details is None:
                raise domain.InvalidStudyPlan("plan summary block detail is invalid")
            semantic = self.decode_block_details(kind, details)
            blocks.append(
                PlanSummaryBlockRecord(
                    starts_at=starts_at,
                    ends_at=ends_at,
                    kind=kind,
                    activity_type=semantic.activity_type,
                    catalog_id=semantic.catalog_id,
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
        block = await session.scalar(
            sa.select(StudyPlanBlockModel)
            .join(StudyPlanModel, StudyPlanModel.id == StudyPlanBlockModel.plan_id)
            .where(
                StudyPlanBlockModel.id == block_id,
                StudyPlanModel.student_id == student_id,
                StudyPlanBlockModel.kind.in_(
                    (
                        domain.BlockKind.STUDY,
                        domain.BlockKind.REVIEW,
                        domain.BlockKind.VIDEO,
                        domain.BlockKind.QUESTIONS,
                    )
                ),
                StudyPlanBlockModel.starts_at <= started_at,
                StudyPlanBlockModel.ends_at > started_at,
            )
            .with_for_update(read=True, key_share=True)
        )
        if block is None:
            return None
        return self.decode_block_details(block.kind, block.details).catalog_id

    async def _insert_blocks(
        self, session: AsyncSession, plan: domain.StudyPlan
    ) -> None:
        block_values: list[dict[Any, Any]] = [
            self._block_values(plan, block) for block in plan.blocks
        ]
        if block_values:
            await session.execute(sa.insert(StudyPlanBlockModel).values(block_values))

    @staticmethod
    def _block_values(
        plan: domain.StudyPlan, block: domain.PlanBlock
    ) -> dict[Any, Any]:
        questions_block_id: domain.PlanBlockId | None = None
        if isinstance(block, domain.ActivityBlock):
            details: dict[str, object] = {
                "activity_type": block.activity_type.value,
                "note": block.note,
            }
        elif isinstance(block, (domain.StudyBlock, domain.ReviewBlock)):
            details = {
                "catalog_id": str(block.catalog_id),
                "material": block.material.value,
                "resource_ids": [str(item) for item in block.resource_ids],
                "note": block.note,
            }
        elif isinstance(block, domain.VideoBlock):
            details = {
                "catalog_id": str(block.catalog_id),
                "instructor_ids": [str(item) for item in block.instructor_ids],
                "note": block.note,
            }
        elif isinstance(block, domain.QuestionsBlock):
            details = {
                "catalog_id": str(block.catalog_id),
                "question_type": block.question_type.value,
                "question_mode": block.question_mode.value,
                "question_origin": block.question_origin.value,
                "suggested_question_count": block.suggested_question_count,
                "resource_ids": [str(item) for item in block.resource_ids],
                "note": block.note,
            }
        else:
            questions_block_id = block.questions_block_id
            details = {"note": block.note}
        return {
            StudyPlanBlockModel.id: block.block_id,
            StudyPlanBlockModel.plan_id: plan.plan_id,
            StudyPlanBlockModel.starts_at: block.starts_at,
            StudyPlanBlockModel.ends_at: block.ends_at,
            StudyPlanBlockModel.kind: block.kind,
            StudyPlanBlockModel.questions_block_id: questions_block_id,
            StudyPlanBlockModel.details: details,
        }

    @staticmethod
    def _resource_ids(details: dict[str, object]) -> tuple[domain.ResourceId, ...]:
        values = details.get("resource_ids", [])
        if not _is_string_list(values):
            raise domain.InvalidStudyPlan("block resource details are invalid")
        try:
            return tuple(domain.ResourceId(UUID(item)) for item in values)
        except ValueError as error:
            raise domain.InvalidStudyPlan(
                "block resource details are invalid"
            ) from error

    @staticmethod
    def _instructor_ids(
        details: dict[str, object],
    ) -> tuple[domain.InstructorId, ...]:
        values = details.get("instructor_ids", [])
        if not _is_string_list(values):
            raise domain.InvalidStudyPlan("block instructor details are invalid")
        try:
            return tuple(domain.InstructorId(UUID(item)) for item in values)
        except ValueError as error:
            raise domain.InvalidStudyPlan(
                "block instructor details are invalid"
            ) from error

    @classmethod
    def decode_block_details(
        cls,
        kind: domain.BlockKind,
        details: dict[str, object],
    ) -> _BlockDetails:
        note = _note(details)
        if kind is domain.BlockKind.ACTIVITY:
            _expect_keys(details, {"activity_type", "note"})
            return _BlockDetails(
                note=note,
                activity_type=_enum_value(
                    details, "activity_type", domain.ActivityType
                ),
            )
        if kind in (domain.BlockKind.STUDY, domain.BlockKind.REVIEW):
            _expect_keys(details, {"catalog_id", "material", "resource_ids", "note"})
            return _BlockDetails(
                note=note,
                catalog_id=_catalog_id(details),
                material=_enum_value(details, "material", domain.StudyMaterial),
                resource_ids=cls._resource_ids(details),
            )
        if kind is domain.BlockKind.VIDEO:
            _expect_keys(details, {"catalog_id", "instructor_ids", "note"})
            return _BlockDetails(
                note=note,
                catalog_id=_catalog_id(details),
                instructor_ids=cls._instructor_ids(details),
            )
        if kind is domain.BlockKind.QUESTIONS:
            _expect_keys(
                details,
                {
                    "catalog_id",
                    "question_type",
                    "question_mode",
                    "question_origin",
                    "suggested_question_count",
                    "resource_ids",
                    "note",
                },
            )
            count = details.get("suggested_question_count")
            if count is not None and (
                isinstance(count, bool) or not isinstance(count, int)
            ):
                raise domain.InvalidStudyPlan("question count detail is invalid")
            return _BlockDetails(
                note=note,
                catalog_id=_catalog_id(details),
                question_type=_enum_value(
                    details, "question_type", domain.QuestionType
                ),
                question_mode=_enum_value(
                    details, "question_mode", domain.QuestionMode
                ),
                question_origin=_enum_value(
                    details, "question_origin", domain.QuestionOrigin
                ),
                suggested_question_count=count,
                resource_ids=cls._resource_ids(details),
            )
        _expect_keys(details, {"note"})
        return _BlockDetails(note=note)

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
                        sa.Nullable(StudyPlanQuestionResultModel.actual_question_count),
                        sa.Nullable(StudyPlanQuestionResultModel.wrong_question_count),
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
                        StudyPlanActivityBlockReportModel,
                        StudyPlanActivityBlockReportModel.block_id
                        == StudyPlanBlockModel.id,
                    )
                    .outerjoin(
                        StudyPlanLearningBlockReportModel,
                        StudyPlanLearningBlockReportModel.block_id
                        == StudyPlanBlockModel.id,
                    )
                    .outerjoin(
                        StudyPlanQuestionResultModel,
                        StudyPlanQuestionResultModel.report_block_id
                        == StudyPlanBlockModel.id,
                    )
                    .where(StudyPlanBlockModel.plan_id == plan_id)
                    .order_by(StudyPlanBlockModel.starts_at)
                )
            )
            .tuples()
            .all()
        )
        blocks: list[PlanDetailBlockRecord] = []
        for row in rows:
            (
                block,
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
            semantic = StudyPlanRepo.decode_block_details(block.kind, block.details)
            blocks.append(
                PlanDetailBlockRecord(
                    block_id=block.id,
                    starts_at=block.starts_at,
                    ends_at=block.ends_at,
                    kind=block.kind,
                    note=semantic.note,
                    activity_type=semantic.activity_type,
                    catalog_id=semantic.catalog_id,
                    material=semantic.material,
                    question_type=semantic.question_type,
                    question_mode=semantic.question_mode,
                    question_origin=semantic.question_origin,
                    suggested_question_count=semantic.suggested_question_count,
                    questions_block_id=block.questions_block_id,
                    resource_ids=semantic.resource_ids,
                    instructor_ids=semantic.instructor_ids,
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
        blocks: list[domain.PlanBlock] = []
        for block in block_models:
            semantic = self.decode_block_details(block.kind, block.details)
            if block.kind is domain.BlockKind.ACTIVITY:
                if semantic.activity_type is None:
                    raise domain.InvalidStudyPlan("activity block detail is invalid")
                blocks.append(
                    domain.ActivityBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        activity_type=semantic.activity_type,
                        note=semantic.note,
                    )
                )
            elif block.kind in (domain.BlockKind.STUDY, domain.BlockKind.REVIEW):
                if semantic.catalog_id is None or semantic.material is None:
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
                        catalog_id=semantic.catalog_id,
                        material=semantic.material,
                        resource_ids=semantic.resource_ids,
                        note=semantic.note,
                    )
                )
            elif block.kind is domain.BlockKind.VIDEO:
                if semantic.catalog_id is None:
                    raise domain.InvalidStudyPlan("video block detail is invalid")
                blocks.append(
                    domain.VideoBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        catalog_id=semantic.catalog_id,
                        instructor_ids=semantic.instructor_ids,
                        note=semantic.note,
                    )
                )
            elif block.kind is domain.BlockKind.QUESTIONS:
                if (
                    semantic.catalog_id is None
                    or semantic.question_type is None
                    or semantic.question_mode is None
                    or semantic.question_origin is None
                ):
                    raise domain.InvalidStudyPlan("question block detail is invalid")
                blocks.append(
                    domain.QuestionsBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        catalog_id=semantic.catalog_id,
                        question_type=semantic.question_type,
                        question_mode=semantic.question_mode,
                        question_origin=semantic.question_origin,
                        suggested_question_count=semantic.suggested_question_count,
                        resource_ids=semantic.resource_ids,
                        note=semantic.note,
                    )
                )
            else:
                if block.questions_block_id is None:
                    raise domain.InvalidStudyPlan(
                        "question report block detail is invalid"
                    )
                blocks.append(
                    domain.QuestionReportBlock(
                        block_id=domain.PlanBlockId(block.id),
                        starts_at=block.starts_at,
                        ends_at=block.ends_at,
                        questions_block_id=domain.PlanBlockId(block.questions_block_id),
                        note=semantic.note,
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
                    .where(
                        StudyPlanBlockModel.id == block_id,
                        StudyPlanBlockModel.kind == domain.BlockKind.ACTIVITY,
                    )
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
                    .where(
                        StudyPlanBlockModel.id == block_id,
                        StudyPlanBlockModel.kind.in_(
                            (
                                domain.BlockKind.STUDY,
                                domain.BlockKind.REVIEW,
                                domain.BlockKind.VIDEO,
                                domain.BlockKind.QUESTIONS,
                            )
                        ),
                    )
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
                        StudyPlanBlockModel.questions_block_id,
                    )
                    .join(
                        StudyPlanBlockModel,
                        StudyPlanBlockModel.plan_id == StudyPlanModel.id,
                    )
                    .where(
                        StudyPlanBlockModel.id == block_id,
                        StudyPlanBlockModel.kind == domain.BlockKind.QUESTION_REPORT,
                    )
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
