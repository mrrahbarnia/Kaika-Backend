from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any, TypeGuard, cast
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from .. import domain
from .db_models import (
    ActivityBlockDetailsPayload,
    BlockDetailsPayload,
    LearningBlockDetailsPayload,
    QuestionsBlockDetailsPayload,
    StudyPlanBlockModel,
    StudyPlanModel,
    StudyPlanTodoModel,
    VideoBlockDetailsPayload,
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
    creator_id: domain.CreatorId
    plan_date: date
    source: domain.PlanSource
    plan_id: domain.PlanId | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    catalog_id: domain.CatalogId | None = None
    question_mode: domain.QuestionMode | None = None
    has_existing_report: bool = False


@dataclass(frozen=True, kw_only=True)
class StudyBlockExecutionInfo:
    plan_id: domain.PlanId
    student_id: domain.StudentId
    plan_date: date
    block_kind: domain.BlockKind
    catalog_id: domain.CatalogId
    question_mode: domain.QuestionMode | None = None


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


def _required_string(details: Mapping[str, object], key: str) -> str:
    value = details.get(key)
    if not isinstance(value, str):
        raise domain.InvalidStudyPlan("block details are invalid")

    return value


def _enum_value[E: StrEnum](
    details: Mapping[str, object], key: str, enum_type: type[E]
) -> E:
    try:
        return enum_type(_required_string(details, key))
    except ValueError as error:
        raise domain.InvalidStudyPlan("block details are invalid") from error


def _catalog_id(details: Mapping[str, object]) -> domain.CatalogId:
    try:
        return domain.CatalogId(UUID(_required_string(details, "catalog_id")))
    except ValueError as error:
        raise domain.InvalidStudyPlan("block catalog detail is invalid") from error


def _note(details: Mapping[str, object]) -> str | None:
    value = details.get("note")
    if value is not None and not isinstance(value, str):
        raise domain.InvalidStudyPlan("block note detail is invalid")
    return value


def _expect_keys(details: Mapping[str, object], keys: set[str]) -> None:
    if set(details) != keys:
        raise domain.InvalidStudyPlan("block detail shape is invalid")


def _is_string_list(value: object) -> TypeGuard[list[str]]:
    if not isinstance(value, list):
        return False
    values: list[object] = value  # # type: ignore
    return all(isinstance(item, str) for item in values)


def _report_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise domain.InvalidStudyPlan("report detail is invalid")
    return cast(dict[str, object], value)


def _report_timestamp(details: dict[str, object], key: str) -> datetime:
    value = details.get(key)
    if not isinstance(value, str):
        raise domain.InvalidStudyPlan("report timestamp detail is invalid")
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError as error:
        raise domain.InvalidStudyPlan("report timestamp detail is invalid") from error
    offset = timestamp.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise domain.InvalidStudyPlan("report timestamp detail is invalid")
    return timestamp


def _report_note(details: dict[str, object], key: str) -> str | None:
    value = details.get(key)
    if value is not None and not isinstance(value, str):
        raise domain.InvalidStudyPlan("report note detail is invalid")
    return value


def _completion_report(value: object) -> CompletionReportRecord:
    details = _report_object(value)
    completed = details.get("completed")
    if not isinstance(completed, bool):
        raise domain.InvalidStudyPlan("completion report detail is invalid")
    return CompletionReportRecord(
        completed=completed,
        note=_report_note(details, "note"),
        updated_at=_report_timestamp(details, "updated_at"),
    )


def _learning_report(value: object) -> LearningReportRecord:
    details = _report_object(value)
    reason_value = details.get("incomplete_reason")
    if reason_value is not None and not isinstance(reason_value, str):
        raise domain.InvalidStudyPlan("learning report detail is invalid")
    try:
        reason = (
            domain.LearningIncompleteReason(reason_value)
            if reason_value is not None
            else None
        )
    except ValueError as error:
        raise domain.InvalidStudyPlan("learning report detail is invalid") from error
    return LearningReportRecord(
        note=_report_note(details, "note"),
        incomplete_reason=reason,
        incomplete_reason_other_note=_report_note(
            details, "incomplete_reason_other_note"
        ),
        updated_at=_report_timestamp(details, "updated_at"),
    )


def _report_count(details: dict[str, object], key: str) -> int:
    value = details.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise domain.InvalidStudyPlan("question result detail is invalid")
    return value


def _outcome_reason(
    details: dict[str, object], key: str
) -> domain.QuestionOutcomeReason | None:
    value = details.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise domain.InvalidStudyPlan("question result detail is invalid")
    try:
        return domain.QuestionOutcomeReason(value)
    except ValueError as error:
        raise domain.InvalidStudyPlan("question result detail is invalid") from error


def _question_result(value: object) -> QuestionResultRecord:
    details = _report_object(value)
    return QuestionResultRecord(
        actual_question_count=_report_count(details, "actual_question_count"),
        wrong_question_count=_report_count(details, "wrong_question_count"),
        unanswered_question_count=_report_count(details, "unanswered_question_count"),
        wrong_reason=_outcome_reason(details, "wrong_reason"),
        unanswered_reason=_outcome_reason(details, "unanswered_reason"),
        wrong_reason_other_note=_report_note(details, "wrong_reason_other_note"),
        unanswered_reason_other_note=_report_note(
            details, "unanswered_reason_other_note"
        ),
        note=_report_note(details, "note"),
        updated_at=_report_timestamp(details, "updated_at"),
    )


class StudyPlanRepo:
    async def student_ids_with_complete_plan_range(
        self,
        session: AsyncSession,
        *,
        student_ids: tuple[domain.StudentId, ...],
        creator_id: domain.CreatorId,
        range_start: date,
        range_end: date,
    ) -> frozenset[domain.StudentId]:
        """
        SELECT study_plans.student_id
        FROM study_plans
        WHERE study_plans.student_id IN (:student_ids)
          AND study_plans.creator_id = :creator_id
          AND study_plans.source = 'COUNSELOR'
          AND study_plans.plan_date >= :range_start
          AND study_plans.plan_date <= :range_end
        GROUP BY study_plans.student_id
        HAVING COUNT(DISTINCT study_plans.plan_date) = :required_day_count;
        """
        if not student_ids:
            return frozenset()

        required_day_count = (range_end - range_start).days + 1
        statement = (
            sa.select(StudyPlanModel.student_id)
            .where(
                StudyPlanModel.student_id.in_(student_ids),
                StudyPlanModel.creator_id == creator_id,
                StudyPlanModel.source == domain.PlanSource.COUNSELOR,
                StudyPlanModel.plan_date >= range_start,
                StudyPlanModel.plan_date <= range_end,
            )
            .group_by(StudyPlanModel.student_id)
            .having(
                sa.func.count(sa.distinct(StudyPlanModel.plan_date))
                == required_day_count
            )
        )
        return frozenset((await session.scalars(statement)).all())

    async def add(self, session: AsyncSession, plan: domain.StudyPlan) -> None:
        """
        INSERT INTO study_plans (id, student_id, source, creator_id, plan_date, revision, created_at, updated_at)
        VALUES (:plan_id, :student_id, :source, :creator_id, :plan_date, :revision, :created_at, :updated_at);

        -- And inserts child todos and blocks via _insert_todos and _insert_blocks.
        """
        await session.execute(sa.insert(StudyPlanModel).values(self._plan_values(plan)))
        await self._insert_todos(session, plan)
        await self._insert_blocks(session, plan)

    async def get_by_id(
        self,
        session: AsyncSession,
        plan_id: domain.PlanId,
    ) -> domain.StudyPlan | None:
        """
        SELECT * FROM study_plans WHERE id = :plan_id;

        -- And rehydrates domain entity with child todos and blocks via _domain.
        """
        statement = sa.select(StudyPlanModel).where(StudyPlanModel.id == plan_id)
        model = await session.scalar(statement)

        return await self._domain(session, model) if model is not None else None

    async def get_detail_root(
        self,
        session: AsyncSession,
        plan_id: domain.PlanId,
    ) -> PlanDetailRootRecord | None:
        """
        SELECT * FROM study_plans WHERE id = :plan_id;
        """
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
        """
        -- Fetches child todos and blocks for plan detail:
        SELECT * FROM study_plan_todos WHERE plan_id = :plan_id ORDER BY position;
        SELECT * FROM study_plan_blocks WHERE plan_id = :plan_id ORDER BY starts_at;
        """
        todos = await self._detail_todos(session, root.plan_id)
        blocks = await self._detail_blocks(session, root.plan_id)
        return PlanDetailRecord(root=root, todos=todos, blocks=blocks)

    async def get_deletion_candidate(
        self,
        session: AsyncSession,
        plan_id: domain.PlanId,
    ) -> domain.StudyPlanDeletionCandidate | None:
        """
        SELECT * FROM study_plans WHERE id = :plan_id;
        """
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
        """
        SELECT * FROM study_plans WHERE id = :plan_id;
        """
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
        creator_id: domain.CreatorId | None = None,
        source: domain.PlanSource | None = None,
    ) -> tuple[PlanSummaryRecord, ...]:
        """
        SELECT
            study_plans.*,
            study_plan_blocks.starts_at,
            study_plan_blocks.ends_at,
            study_plan_blocks.kind,
            study_plan_blocks.details
        FROM study_plans
        LEFT OUTER JOIN study_plan_blocks ON study_plan_blocks.plan_id = study_plans.id
        WHERE study_plans.student_id = :student_id
          AND study_plans.plan_date IN (:plan_dates)
          [AND study_plans.creator_id = :creator_id]
          [AND study_plans.source = :source]
        ORDER BY study_plans.plan_date, study_plans.source, study_plan_blocks.starts_at;
        """
        query = (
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
                StudyPlanModel.plan_date.in_(plan_dates),
            )
        )
        if creator_id is not None:
            query = query.where(StudyPlanModel.creator_id == creator_id)
        if source is not None:
            query = query.where(StudyPlanModel.source == source)

        rows = (
            (
                await session.execute(
                    query.order_by(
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
        """
        UPDATE study_plans
        SET id = :id, student_id = :student_id, source = :source, creator_id = :creator_id, plan_date = :plan_date, revision = :revision, created_at = :created_at, updated_at = :updated_at
        WHERE id = :plan_id AND revision = :expected_revision
        RETURNING id;

        DELETE FROM study_plan_blocks WHERE plan_id = :plan_id;
        DELETE FROM study_plan_todos WHERE plan_id = :plan_id;

        -- And inserts child todos and blocks via _insert_todos and _insert_blocks.
        """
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
        """
        DELETE FROM study_plans WHERE id = :plan_id RETURNING id;
        """
        deleted_plan_id = await session.scalar(
            sa.delete(StudyPlanModel)
            .where(StudyPlanModel.id == plan_id)
            .returning(StudyPlanModel.id)
        )
        return deleted_plan_id is not None

    async def delete_future_counselor_plans(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        creator_id: domain.CreatorId,
        cutoff_date: date,
        created_before_or_at: datetime,
    ) -> None:
        """
        DELETE FROM study_plans
        WHERE student_id = :student_id
          AND creator_id = :creator_id
          AND source = 'COUNSELOR'
          AND plan_date > :cutoff_date
          AND created_at <= :created_before_or_at;
        """
        statement = sa.delete(StudyPlanModel).where(
            StudyPlanModel.student_id == student_id,
            StudyPlanModel.creator_id == creator_id,
            StudyPlanModel.source == domain.PlanSource.COUNSELOR,
            StudyPlanModel.plan_date > cutoff_date,
            StudyPlanModel.created_at <= created_before_or_at,
        )
        await session.execute(statement)

    async def resolve_study_block_catalog(
        self,
        session: AsyncSession,
        *,
        block_id: domain.PlanBlockId,
        student_id: domain.StudentId,
        started_at: datetime,
    ) -> domain.CatalogId | None:
        """
        SELECT study_plan_blocks.*
        FROM study_plan_blocks
        JOIN study_plans ON study_plans.id = study_plan_blocks.plan_id
        WHERE study_plan_blocks.id = :block_id
          AND study_plans.student_id = :student_id
          AND study_plan_blocks.kind IN ('STUDY', 'REVIEW', 'VIDEO', 'QUESTIONS')
          AND study_plan_blocks.starts_at <= :started_at
          AND study_plan_blocks.ends_at > :started_at
        FOR KEY SHARE;
        """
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

    async def get_block_execution_info(
        self, session: AsyncSession, block_id: domain.PlanBlockId
    ) -> StudyBlockExecutionInfo | None:
        """
        SELECT
            study_plans.id, study_plans.student_id, study_plans.plan_date,
            study_plan_blocks.kind, study_plan_blocks.details
        FROM study_plans
        JOIN study_plan_blocks ON study_plan_blocks.plan_id = study_plans.id
        WHERE study_plan_blocks.id = :block_id
          AND study_plan_blocks.kind IN ('STUDY', 'REVIEW', 'VIDEO', 'QUESTIONS');
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanModel.id,
                        StudyPlanModel.student_id,
                        StudyPlanModel.plan_date,
                        StudyPlanBlockModel.kind,
                        StudyPlanBlockModel.details,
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

        plan_id, student_id, plan_date, kind, details = row
        return self._parse_block_execution_info(
            plan_id=plan_id,
            student_id=student_id,
            plan_date=plan_date,
            kind=kind,
            details=details,
        )

    @staticmethod
    def _parse_block_execution_info(
        *,
        plan_id: domain.PlanId,
        student_id: domain.StudentId,
        plan_date: date,
        kind: domain.BlockKind,
        details: BlockDetailsPayload,
    ) -> StudyBlockExecutionInfo:
        match kind:
            case domain.BlockKind.QUESTIONS:
                q_data = cast(QuestionsBlockDetailsPayload, details)
                return StudyBlockExecutionInfo(
                    plan_id=plan_id,
                    student_id=student_id,
                    plan_date=plan_date,
                    block_kind=kind,
                    catalog_id=domain.CatalogId(UUID(q_data["catalog_id"])),
                    question_mode=domain.QuestionMode(q_data["question_mode"]),
                )

            case domain.BlockKind.STUDY | domain.BlockKind.REVIEW:
                l_data = cast(LearningBlockDetailsPayload, details)
                return StudyBlockExecutionInfo(
                    plan_id=plan_id,
                    student_id=student_id,
                    plan_date=plan_date,
                    block_kind=kind,
                    catalog_id=domain.CatalogId(UUID(l_data["catalog_id"])),
                    question_mode=None,
                )

            case domain.BlockKind.VIDEO:
                v_data = cast(VideoBlockDetailsPayload, details)
                return StudyBlockExecutionInfo(
                    plan_id=plan_id,
                    student_id=student_id,
                    plan_date=plan_date,
                    block_kind=kind,
                    catalog_id=domain.CatalogId(UUID(v_data["catalog_id"])),
                    question_mode=None,
                )

            case domain.BlockKind.ACTIVITY:
                raise domain.InvalidStudyPlan(
                    "activity blocks do not have execution telemetry"
                )

    async def _insert_blocks(
        self, session: AsyncSession, plan: domain.StudyPlan
    ) -> None:
        """
        INSERT INTO study_plan_blocks (id, plan_id, starts_at, ends_at, kind, details)
        VALUES (:id, :plan_id, :starts_at, :ends_at, :kind, :details), ...;
        """
        block_values: list[dict[Any, Any]] = [
            self._block_values(plan, block) for block in plan.blocks
        ]
        if block_values:
            await session.execute(sa.insert(StudyPlanBlockModel).values(block_values))

    @staticmethod
    def _block_values(
        plan: domain.StudyPlan, block: domain.PlanBlock
    ) -> dict[Any, Any]:
        details: BlockDetailsPayload
        match block:
            case domain.ActivityBlock():
                activity_payload: ActivityBlockDetailsPayload = {
                    "activity_type": block.activity_type.value,
                    "note": block.note,
                }
                details = activity_payload
            case domain.StudyBlock() | domain.ReviewBlock():
                learning_payload: LearningBlockDetailsPayload = {
                    "catalog_id": str(block.catalog_id),
                    "material": block.material.value,
                    "resource_ids": [str(item) for item in block.resource_ids],
                    "note": block.note,
                }
                details = learning_payload
            case domain.VideoBlock():
                video_payload: VideoBlockDetailsPayload = {
                    "catalog_id": str(block.catalog_id),
                    "instructor_ids": [str(item) for item in block.instructor_ids],
                    "note": block.note,
                }
                details = video_payload
            case domain.QuestionsBlock():
                questions_payload: QuestionsBlockDetailsPayload = {
                    "catalog_id": str(block.catalog_id),
                    "question_type": block.question_type.value,
                    "question_mode": block.question_mode.value,
                    "question_origin": block.question_origin.value,
                    "suggested_question_count": block.suggested_question_count,
                    "resource_ids": [str(item) for item in block.resource_ids],
                    "note": block.note,
                }
                details = questions_payload
            case _:
                raise ValueError("Invalid block kind")

        return {
            StudyPlanBlockModel.id: block.block_id,
            StudyPlanBlockModel.plan_id: plan.plan_id,
            StudyPlanBlockModel.starts_at: block.starts_at,
            StudyPlanBlockModel.ends_at: block.ends_at,
            StudyPlanBlockModel.kind: block.kind,
            StudyPlanBlockModel.details: details,
        }

    @staticmethod
    def _resource_ids(details: Mapping[str, object]) -> tuple[domain.ResourceId, ...]:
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
        details: Mapping[str, object],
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
        details: BlockDetailsPayload,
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
        raise domain.InvalidStudyPlan("block kind is invalid")

    @staticmethod
    async def _insert_todos(session: AsyncSession, plan: domain.StudyPlan) -> None:
        """
        INSERT INTO study_plan_todos (id, plan_id, kind, scheduled_at, text, position)
        VALUES (:id, :plan_id, :kind, :scheduled_at, :text, :position), ...;
        """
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
        """
        SELECT * FROM study_plan_todos WHERE plan_id = :plan_id ORDER BY position;
        """
        todos = (
            await session.scalars(
                sa.select(StudyPlanTodoModel)
                .where(StudyPlanTodoModel.plan_id == plan_id)
                .order_by(StudyPlanTodoModel.position)
            )
        ).all()
        return tuple(
            PlanDetailTodoRecord(
                todo_id=todo.id,
                kind=todo.kind,
                scheduled_at=todo.scheduled_at,
                text=todo.text,
                report=(
                    _completion_report(todo.report) if todo.report is not None else None
                ),
            )
            for todo in todos
        )

    @staticmethod
    async def _detail_blocks(
        session: AsyncSession, plan_id: domain.PlanId
    ) -> tuple[PlanDetailBlockRecord, ...]:
        """
        SELECT * FROM study_plan_blocks WHERE plan_id = :plan_id ORDER BY starts_at;
        """
        rows = (
            await session.scalars(
                sa.select(StudyPlanBlockModel)
                .where(StudyPlanBlockModel.plan_id == plan_id)
                .order_by(StudyPlanBlockModel.starts_at)
            )
        ).all()
        blocks: list[PlanDetailBlockRecord] = []
        for block in rows:
            activity_report: CompletionReportRecord | None = None
            learning_report: LearningReportRecord | None = None
            question_result: QuestionResultRecord | None = None
            if block.report is not None:
                if block.kind is domain.BlockKind.ACTIVITY:
                    activity_report = _completion_report(block.report)
                elif block.kind in (
                    domain.BlockKind.STUDY,
                    domain.BlockKind.REVIEW,
                    domain.BlockKind.VIDEO,
                ):
                    learning_report = _learning_report(block.report)
                elif block.kind is domain.BlockKind.QUESTIONS:
                    report = _report_object(block.report)
                    learning = report.get("learning")
                    result = report.get("question_result")
                    if learning is not None:
                        learning_report = _learning_report(learning)
                    if result is not None:
                        question_result = _question_result(result)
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
        """
        SELECT * FROM study_plan_todos WHERE plan_id = :plan_id ORDER BY position;
        SELECT * FROM study_plan_blocks WHERE plan_id = :plan_id ORDER BY starts_at;
        """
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
                raise domain.InvalidStudyPlan("block kind is invalid")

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
        """
        SELECT study_plans.student_id, study_plans.creator_id, study_plans.plan_date, study_plans.source
        FROM study_plans
        JOIN study_plan_todos ON study_plan_todos.plan_id = study_plans.id
        WHERE study_plan_todos.id = :todo_id;
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanModel.student_id,
                        StudyPlanModel.creator_id,
                        StudyPlanModel.plan_date,
                        StudyPlanModel.source,
                    )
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

        student_id, creator_id, plan_date, source = row
        return ReportTargetRecord(
            student_id=student_id,
            creator_id=creator_id,
            plan_date=plan_date,
            source=source,
        )

    async def get_activity_target(
        self, session: AsyncSession, block_id: domain.PlanBlockId
    ) -> ReportTargetRecord | None:
        """
        SELECT
            study_plans.student_id, study_plans.creator_id, study_plans.plan_date,
            study_plans.source, study_plan_blocks.starts_at, study_plan_blocks.ends_at
        FROM study_plans
        JOIN study_plan_blocks ON study_plan_blocks.plan_id = study_plans.id
        WHERE study_plan_blocks.id = :block_id
          AND study_plan_blocks.kind = 'ACTIVITY';
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanModel.student_id,
                        StudyPlanModel.creator_id,
                        StudyPlanModel.plan_date,
                        StudyPlanModel.source,
                        StudyPlanBlockModel.starts_at,
                        StudyPlanBlockModel.ends_at,
                    )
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
        student_id, creator_id, plan_date, source, starts_at, ends_at = row
        return ReportTargetRecord(
            student_id=student_id,
            creator_id=creator_id,
            plan_date=plan_date,
            source=source,
            starts_at=starts_at,
            ends_at=ends_at,
        )

    async def get_learning_target(
        self, session: AsyncSession, block_id: domain.PlanBlockId
    ) -> ReportTargetRecord | None:
        """
        SELECT
            study_plans.student_id, study_plans.creator_id, study_plans.plan_date,
            study_plans.source, study_plan_blocks.starts_at, study_plan_blocks.ends_at
        FROM study_plans
        JOIN study_plan_blocks ON study_plan_blocks.plan_id = study_plans.id
        WHERE study_plan_blocks.id = :block_id
          AND study_plan_blocks.kind IN ('STUDY', 'REVIEW', 'VIDEO', 'QUESTIONS');
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanModel.student_id,
                        StudyPlanModel.creator_id,
                        StudyPlanModel.plan_date,
                        StudyPlanModel.source,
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

        student_id, creator_id, plan_date, source, starts_at, ends_at = row
        return ReportTargetRecord(
            student_id=student_id,
            creator_id=creator_id,
            plan_date=plan_date,
            source=source,
            starts_at=starts_at,
            ends_at=ends_at,
        )

    async def get_question_target(
        self, session: AsyncSession, block_id: domain.PlanBlockId
    ) -> ReportTargetRecord | None:
        """
        SELECT
            study_plans.id, study_plans.student_id, study_plans.creator_id, study_plans.plan_date,
            study_plans.source, study_plan_blocks.starts_at, study_plan_blocks.ends_at,
            study_plan_blocks.details, study_plan_blocks.report
        FROM study_plans
        JOIN study_plan_blocks ON study_plan_blocks.plan_id = study_plans.id
        WHERE study_plan_blocks.id = :block_id
          AND study_plan_blocks.kind = 'QUESTIONS';
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        StudyPlanModel.id,
                        StudyPlanModel.student_id,
                        StudyPlanModel.creator_id,
                        StudyPlanModel.plan_date,
                        StudyPlanModel.source,
                        StudyPlanBlockModel.starts_at,
                        StudyPlanBlockModel.ends_at,
                        StudyPlanBlockModel.details,
                        StudyPlanBlockModel.report,
                    )
                    .join(
                        StudyPlanBlockModel,
                        StudyPlanBlockModel.plan_id == StudyPlanModel.id,
                    )
                    .where(
                        StudyPlanBlockModel.id == block_id,
                        StudyPlanBlockModel.kind == domain.BlockKind.QUESTIONS,
                    )
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        (
            plan_id,
            student_id,
            creator_id,
            plan_date,
            source,
            starts_at,
            ends_at,
            details,
            report,
        ) = row
        q_data = cast(QuestionsBlockDetailsPayload, details)
        catalog_id = domain.CatalogId(UUID(q_data["catalog_id"]))
        question_mode = domain.QuestionMode(q_data["question_mode"])
        has_existing_report = (
            isinstance(report, dict) and report.get("question_result") is not None
        )
        return ReportTargetRecord(
            student_id=student_id,
            creator_id=creator_id,
            plan_date=plan_date,
            source=source,
            plan_id=plan_id,
            starts_at=starts_at,
            ends_at=ends_at,
            catalog_id=catalog_id,
            question_mode=question_mode,
            has_existing_report=has_existing_report,
        )

    @staticmethod
    def _replace_report(
        column: InstrumentedAttribute[dict[str, object] | None],
        payload: dict[str, object],
    ) -> sa.ColumnElement[object]:
        value = sa.cast(payload, JSONB)
        created_at = sa.func.coalesce(column["created_at"], value["created_at"])
        path = sa.cast(["created_at"], sa.ARRAY(sa.Text()))
        return sa.func.jsonb_set(value, path, created_at, True)

    @staticmethod
    def _replace_report_facet(
        column: InstrumentedAttribute[dict[str, object] | None],
        *,
        facet: str,
        payload: dict[str, object],
    ) -> sa.ColumnElement[object]:
        raw_value = sa.cast(payload, JSONB)
        created_at_path = sa.cast([facet, "created_at"], sa.ARRAY(sa.Text()))
        old_created_at = column.op("#>")(created_at_path)
        value = sa.func.jsonb_set(
            raw_value,
            sa.cast(["created_at"], sa.ARRAY(sa.Text())),
            sa.func.coalesce(old_created_at, raw_value["created_at"]),
            True,
        )
        base = sa.func.coalesce(
            column,
            sa.cast({"learning": None, "question_result": None}, JSONB),
        )
        path = sa.cast([facet], sa.ARRAY(sa.Text()))
        return sa.func.jsonb_set(base, path, value, True)

    async def upsert_todo(
        self, session: AsyncSession, report: domain.TodoReport
    ) -> None:
        """
        UPDATE study_plan_todos
        SET report = jsonb_set(
            CAST(:payload AS jsonb),
            '{created_at}',
            COALESCE(report->'created_at', CAST(:payload AS jsonb)->'created_at'),
            true
        )
        WHERE id = :todo_id;
        """
        payload: dict[str, object] = {
            "completed": report.completed,
            "note": report.note,
            "created_at": report.updated_at.isoformat(),
            "updated_at": report.updated_at.isoformat(),
        }
        await session.execute(
            sa.update(StudyPlanTodoModel)
            .where(StudyPlanTodoModel.id == report.todo_id)
            .values(
                {
                    StudyPlanTodoModel.report: self._replace_report(
                        StudyPlanTodoModel.report, payload
                    )
                }
            )
        )

    async def upsert_activity(
        self, session: AsyncSession, report: domain.ActivityBlockReport
    ) -> None:
        """
        UPDATE study_plan_blocks
        SET report = jsonb_set(
            CAST(:payload AS jsonb),
            '{created_at}',
            COALESCE(report->'created_at', CAST(:payload AS jsonb)->'created_at'),
            true
        )
        WHERE id = :block_id AND kind = 'ACTIVITY';
        """
        payload: dict[str, object] = {
            "completed": report.completed,
            "note": report.note,
            "created_at": report.updated_at.isoformat(),
            "updated_at": report.updated_at.isoformat(),
        }
        await session.execute(
            sa.update(StudyPlanBlockModel)
            .where(
                StudyPlanBlockModel.id == report.block_id,
                StudyPlanBlockModel.kind == domain.BlockKind.ACTIVITY,
            )
            .values(
                {
                    StudyPlanBlockModel.report: self._replace_report(
                        StudyPlanBlockModel.report, payload
                    )
                }
            )
        )

    async def upsert_learning(
        self, session: AsyncSession, report: domain.LearningBlockReport
    ) -> None:
        """
        UPDATE study_plan_blocks
        SET report = CASE
            WHEN kind = 'QUESTIONS' THEN
                jsonb_set(
                    COALESCE(report, '{"learning": null, "question_result": null}'::jsonb),
                    '{learning}',
                    jsonb_set(
                        CAST(:payload AS jsonb),
                        '{created_at}',
                        COALESCE(report#>'{learning,created_at}', CAST(:payload AS jsonb)->'created_at'),
                        true
                    ),
                    true
                )
            ELSE
                jsonb_set(
                    CAST(:payload AS jsonb),
                    '{created_at}',
                    COALESCE(report->'created_at', CAST(:payload AS jsonb)->'created_at'),
                    true
                )
        END
        WHERE id = :block_id AND kind IN ('STUDY', 'REVIEW', 'VIDEO', 'QUESTIONS');
        """
        payload: dict[str, object] = {
            "note": report.note,
            "incomplete_reason": (
                report.incomplete_reason.value
                if report.incomplete_reason is not None
                else None
            ),
            "incomplete_reason_other_note": report.incomplete_reason_other_note,
            "created_at": report.updated_at.isoformat(),
            "updated_at": report.updated_at.isoformat(),
        }
        direct = self._replace_report(StudyPlanBlockModel.report, payload)
        questions = self._replace_report_facet(
            StudyPlanBlockModel.report, facet="learning", payload=payload
        )
        await session.execute(
            sa.update(StudyPlanBlockModel)
            .where(
                StudyPlanBlockModel.id == report.block_id,
                StudyPlanBlockModel.kind.in_(
                    (
                        domain.BlockKind.STUDY,
                        domain.BlockKind.REVIEW,
                        domain.BlockKind.VIDEO,
                        domain.BlockKind.QUESTIONS,
                    )
                ),
            )
            .values(
                {
                    StudyPlanBlockModel.report: sa.case(
                        (
                            StudyPlanBlockModel.kind == domain.BlockKind.QUESTIONS,
                            questions,
                        ),
                        else_=direct,
                    )
                }
            )
        )

    async def upsert_question_result(
        self, session: AsyncSession, result: domain.QuestionResult
    ) -> None:
        """
        UPDATE study_plan_blocks
        SET report = jsonb_set(
            COALESCE(report, '{"learning": null, "question_result": null}'::jsonb),
            '{question_result}',
            jsonb_set(
                CAST(:payload AS jsonb),
                '{created_at}',
                COALESCE(report#>'{question_result,created_at}', CAST(:payload AS jsonb)->'created_at'),
                true
            ),
            true
        )
        WHERE id = :block_id AND kind = 'QUESTIONS';
        """
        payload: dict[str, object] = {
            "actual_question_count": result.actual_question_count,
            "wrong_question_count": result.wrong_question_count,
            "unanswered_question_count": result.unanswered_question_count,
            "wrong_reason": (
                result.wrong_reason.value if result.wrong_reason is not None else None
            ),
            "unanswered_reason": (
                result.unanswered_reason.value
                if result.unanswered_reason is not None
                else None
            ),
            "wrong_reason_other_note": result.wrong_reason_other_note,
            "unanswered_reason_other_note": result.unanswered_reason_other_note,
            "note": result.note,
            "created_at": result.updated_at.isoformat(),
            "updated_at": result.updated_at.isoformat(),
        }
        await session.execute(
            sa.update(StudyPlanBlockModel)
            .where(
                StudyPlanBlockModel.id == result.block_id,
                StudyPlanBlockModel.kind == domain.BlockKind.QUESTIONS,
            )
            .values(
                {
                    StudyPlanBlockModel.report: self._replace_report_facet(
                        StudyPlanBlockModel.report,
                        facet="question_result",
                        payload=payload,
                    )
                }
            )
        )
