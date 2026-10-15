from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import assert_never
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.identity.application import StudentCurriculumLookup
from src.modules.learning_directory.application import (
    CatalogItemLookup,
    CurriculumLookup,
    DirectoryReferenceLookup,
)

from .. import domain
from ..infra import StudyPlanRepo
from . import errors
from .models import (
    ActivityBlockInput,
    ActorContext,
    BlockInput,
    OtherTodoInput,
    PlanScheduleInput,
    PlanView,
    QuestionsBlockInput,
    ReplacePlanCommand,
    ReviewBlockInput,
    SleepTodoInput,
    StudyBlockInput,
    TodoInput,
    VideoBlockInput,
    WakeUpTodoInput,
    to_plan_view,
)


def utc_now() -> datetime:
    return datetime.now(UTC)


def _constraint_name(error: IntegrityError) -> str | None:
    original = error.orig
    driver = original.__cause__ if original is not None else None
    for candidate in (original, driver):
        value = getattr(candidate, "constraint_name", None)
        if isinstance(value, str):
            return value
    return None


class StudyPlanService:
    def __init__(
        self,
        *,
        repo: StudyPlanRepo,
        counselor_lookup: CounselorAssignmentLookup,
        catalog_lookup: CatalogItemLookup,
        reference_lookup: DirectoryReferenceLookup,
        curriculum_lookup: CurriculumLookup,
        student_curriculum_lookup: StudentCurriculumLookup,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._counselor_lookup = counselor_lookup
        self._catalog_lookup = catalog_lookup
        self._reference_lookup = reference_lookup
        self._curriculum_lookup = curriculum_lookup
        self._student_curriculum_lookup = student_curriculum_lookup
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._clock = clock or utc_now

    async def create_self(
        self, actor: ActorContext, schedule: PlanScheduleInput
    ) -> PlanView:
        if not actor.is_student:
            raise errors.StudyPlanningAccessDenied(
                "only students may create self study plans"
            )

        return await self._create(
            actor=actor,
            student_id=domain.StudentId(actor.user_id),
            source=domain.PlanSource.SELF,
            schedule=schedule,
        )

    async def create_for_student(
        self,
        actor: ActorContext,
        student_id: domain.StudentId,
        schedule: PlanScheduleInput,
    ) -> PlanView:
        if not actor.is_counselor:
            raise errors.StudyPlanningAccessDenied(
                "a counselor or administrator account is required"
            )

        try:
            async with self._session_maker.begin() as session:
                await self._require_assignment(session, actor.user_id, student_id)
                return await self._create_in_session(
                    session=session,
                    actor=actor,
                    student_id=student_id,
                    source=domain.PlanSource.COUNSELOR,
                    schedule=schedule,
                )

        except IntegrityError as error:
            if _constraint_name(error) == "uq_study_plans_student_date_source":
                raise errors.StudyPlanAlreadyExists() from error

            raise

    async def replace(
        self,
        actor: ActorContext,
        plan_id: domain.PlanId,
        command: ReplacePlanCommand,
    ) -> PlanView:
        at = self._clock()
        async with self._session_maker.begin() as session:
            candidate = await self._required_replacement_candidate(session, plan_id)
            await self._require_plan_creator_access(session, actor, candidate)
            todos = self._todos(candidate.plan_date, command.todos)
            blocks = self._blocks(candidate.plan_date, command.blocks)
            domain.StudyPlan.validate_content(candidate.plan_date, todos, blocks)
            await self._validate_directory_references(
                session,
                blocks,
                student_id=candidate.student_id,
                enforce_curriculum=True,
            )
            plan = candidate.revise(
                actor_id=domain.CreatorId(actor.user_id),
                expected_revision=command.expected_revision,
                todos=todos,
                blocks=blocks,
                at=at,
            )
            updated = await self._repo.update(
                session,
                plan,
                expected_revision=command.expected_revision,
            )
            if not updated:
                raise domain.StudyPlanRevisionConflict()

            await self._outbox_writer.write(
                session=session, events=candidate.collect_events(), schema_version=1
            )
            return to_plan_view(plan)

    async def delete(self, actor: ActorContext, plan_id: domain.PlanId) -> None:
        at = self._clock()
        async with self._session_maker.begin() as session:
            candidate = await self._required_deletion_candidate(session, plan_id)
            await self._require_plan_creator_access(session, actor, candidate)
            candidate.mark_deleted(actor_id=domain.CreatorId(actor.user_id), at=at)
            deleted = await self._repo.delete(session, plan_id)
            if not deleted:
                raise errors.StudyPlanNotFound()

            await self._outbox_writer.write(
                session=session,
                events=candidate.collect_events(),
                schema_version=1,
            )

    async def delete_future_plans_for_disconnected_counselor(
        self,
        *,
        student_id: domain.StudentId,
        counselor_id: domain.CreatorId,
        occurred_at: datetime,
    ) -> None:
        tehran_date = occurred_at.astimezone(domain.TEHRAN).date()
        current_tehran_date = self._clock().astimezone(domain.TEHRAN).date()
        cutoff_date = max(tehran_date, current_tehran_date)
        async with self._session_maker.begin() as session:
            await self._repo.delete_future_counselor_plans(
                session,
                student_id=student_id,
                creator_id=counselor_id,
                cutoff_date=cutoff_date,
                created_before_or_at=occurred_at,
            )

    async def _create(
        self,
        *,
        actor: ActorContext,
        student_id: domain.StudentId,
        source: domain.PlanSource,
        schedule: PlanScheduleInput,
    ) -> PlanView:
        try:
            async with self._session_maker.begin() as session:
                return await self._create_in_session(
                    session=session,
                    actor=actor,
                    student_id=student_id,
                    source=source,
                    schedule=schedule,
                )

        except IntegrityError as error:
            if _constraint_name(error) == "uq_study_plans_student_date_source":
                raise errors.StudyPlanAlreadyExists() from error

            raise

    async def _create_in_session(
        self,
        *,
        session: AsyncSession,
        actor: ActorContext,
        student_id: domain.StudentId,
        source: domain.PlanSource,
        schedule: PlanScheduleInput,
    ) -> PlanView:
        at = self._clock()
        todos = self._todos(schedule.plan_date, schedule.todos)
        blocks = self._blocks(schedule.plan_date, schedule.blocks)
        plan = domain.StudyPlan(
            plan_id=domain.PlanId(uuid7()),
            student_id=student_id,
            source=source,
            creator_id=domain.CreatorId(actor.user_id),
            plan_date=schedule.plan_date,
            todos=todos,
            blocks=blocks,
            created_at=at,
        )
        plan.assert_can_be_created(at=at)
        await self._validate_directory_references(
            session,
            blocks,
            student_id=student_id,
            enforce_curriculum=True,
        )
        await self._repo.add(session, plan)
        await self._outbox_writer.write(
            session=session, events=plan.collect_events(), schema_version=1
        )

        return to_plan_view(plan)

    @staticmethod
    def _blocks(
        plan_date: date, inputs: tuple[BlockInput, ...]
    ) -> tuple[domain.PlanBlock, ...]:
        generated_ids = [domain.PlanBlockId(uuid7()) for _ in inputs]
        blocks: list[domain.PlanBlock] = []
        for item, block_id in zip(inputs, generated_ids, strict=True):
            starts_at, ends_at = domain.resolve_block_interval(
                plan_date, item.start_time, item.end_time
            )
            match item:
                case ActivityBlockInput() as activity:
                    blocks.append(
                        domain.ActivityBlock(
                            block_id=block_id,
                            starts_at=starts_at,
                            ends_at=ends_at,
                            activity_type=activity.activity_type,
                            note=activity.note,
                        )
                    )
                case StudyBlockInput() as study:
                    blocks.append(
                        domain.StudyBlock(
                            block_id=block_id,
                            starts_at=starts_at,
                            ends_at=ends_at,
                            catalog_id=study.catalog_id,
                            material=study.material,
                            resource_ids=study.resource_ids,
                            note=study.note,
                        )
                    )
                case ReviewBlockInput() as review:
                    blocks.append(
                        domain.ReviewBlock(
                            block_id=block_id,
                            starts_at=starts_at,
                            ends_at=ends_at,
                            catalog_id=review.catalog_id,
                            material=review.material,
                            resource_ids=review.resource_ids,
                            note=review.note,
                        )
                    )
                case VideoBlockInput() as video:
                    blocks.append(
                        domain.VideoBlock(
                            block_id=block_id,
                            starts_at=starts_at,
                            ends_at=ends_at,
                            catalog_id=video.catalog_id,
                            instructor_ids=video.instructor_ids,
                            note=video.note,
                        )
                    )
                case QuestionsBlockInput() as questions:
                    blocks.append(
                        domain.QuestionsBlock(
                            block_id=block_id,
                            starts_at=starts_at,
                            ends_at=ends_at,
                            catalog_id=questions.catalog_id,
                            question_type=questions.question_type,
                            question_mode=questions.question_mode,
                            question_origin=questions.question_origin,
                            suggested_question_count=(
                                questions.suggested_question_count
                            ),
                            resource_ids=questions.resource_ids,
                            note=questions.note,
                        )
                    )
                case _:
                    assert_never(item)

        return tuple(blocks)

    @staticmethod
    def _todos(
        plan_date: date,
        inputs: tuple[TodoInput, ...],
    ) -> tuple[domain.PlanTodo, ...]:
        todos: list[domain.PlanTodo] = []
        for item in inputs:
            todo_id = domain.PlanTodoId(uuid7())
            match item:
                case WakeUpTodoInput() as wake_up:
                    todos.append(
                        domain.WakeUpTodo(
                            todo_id=todo_id,
                            scheduled_at=domain.resolve_todo_clock(
                                plan_date, wake_up.time
                            ),
                        )
                    )
                case SleepTodoInput() as sleep:
                    todos.append(
                        domain.SleepTodo(
                            todo_id=todo_id,
                            scheduled_at=domain.resolve_todo_clock(
                                plan_date, sleep.time
                            ),
                        )
                    )
                case OtherTodoInput() as other:
                    todos.append(
                        domain.OtherTodo(
                            todo_id=todo_id,
                            text=other.text,
                            scheduled_at=(
                                domain.resolve_todo_clock(plan_date, other.time)
                                if other.time is not None
                                else None
                            ),
                        )
                    )
                case _:
                    assert_never(item)

        return tuple(todos)

    async def _validate_directory_references(
        self,
        session: AsyncSession,
        blocks: tuple[domain.PlanBlock, ...],
        *,
        student_id: domain.StudentId,
        enforce_curriculum: bool,
    ) -> None:
        catalog_ids = frozenset(
            UUID(str(block.catalog_id))
            for block in blocks
            if isinstance(
                block,
                (
                    domain.StudyBlock,
                    domain.ReviewBlock,
                    domain.VideoBlock,
                    domain.QuestionsBlock,
                ),
            )
        )
        if enforce_curriculum:
            curriculum_id = (
                await self._student_curriculum_lookup.get_active_student_curriculum_id(
                    session, student_id
                )
            )
            active: frozenset[UUID] = (
                await self._curriculum_lookup.relevant_active_ids(
                    session, curriculum_id, catalog_ids
                )
                if curriculum_id is not None
                else frozenset()
            )
        else:
            active = await self._catalog_lookup.active_ids(session, catalog_ids)

        if active != catalog_ids:
            raise errors.StudyPlanCatalogNotFound()

        resource_ids = frozenset(
            UUID(str(resource_id))
            for block in blocks
            if isinstance(
                block,
                (domain.StudyBlock, domain.ReviewBlock, domain.QuestionsBlock),
            )
            for resource_id in block.resource_ids
        )
        active_resources = await self._reference_lookup.active_resource_ids(
            session, resource_ids
        )
        if active_resources != resource_ids:
            raise errors.StudyPlanDirectoryReferenceNotFound()

        instructor_ids = frozenset(
            UUID(str(instructor_id))
            for block in blocks
            if isinstance(block, domain.VideoBlock)
            for instructor_id in block.instructor_ids
        )
        active_instructors = await self._reference_lookup.active_instructor_ids(
            session, instructor_ids
        )
        if active_instructors != instructor_ids:
            raise errors.StudyPlanDirectoryReferenceNotFound()

    async def _required_deletion_candidate(
        self, session: AsyncSession, plan_id: domain.PlanId
    ) -> domain.StudyPlanDeletionCandidate:
        candidate = await self._repo.get_deletion_candidate(session, plan_id)
        if candidate is None:
            raise errors.StudyPlanNotFound()

        return candidate

    async def _required_replacement_candidate(
        self, session: AsyncSession, plan_id: domain.PlanId
    ) -> domain.StudyPlanReplacementCandidate:
        candidate = await self._repo.get_replacement_candidate(session, plan_id)
        if candidate is None:
            raise errors.StudyPlanNotFound()

        return candidate

    async def _required(
        self, session: AsyncSession, plan_id: domain.PlanId
    ) -> domain.StudyPlan:
        plan = await self._repo.get_by_id(session, plan_id)
        if plan is None:
            raise errors.StudyPlanNotFound()
        return plan

    async def _require_plan_creator_access(
        self,
        session: AsyncSession,
        actor: ActorContext,
        plan: (
            domain.StudyPlan
            | domain.StudyPlanDeletionCandidate
            | domain.StudyPlanReplacementCandidate
        ),
    ) -> None:
        if actor.user_id != plan.creator_id:
            raise errors.StudyPlanningAccessDenied(
                "only the creator may modify this plan"
            )

        if plan.source is domain.PlanSource.COUNSELOR:
            if not actor.is_counselor:
                raise errors.StudyPlanningAccessDenied()

            await self._require_assignment(session, actor.user_id, plan.student_id)
        elif not actor.is_student:
            raise errors.StudyPlanningAccessDenied(
                "only students may modify self plans"
            )

    async def _require_assignment(
        self,
        session: AsyncSession,
        counselor_id: UUID,
        student_id: domain.StudentId,
    ) -> None:
        if not await self._counselor_lookup.is_assigned(
            session,
            counselor_id=counselor_id,
            student_id=student_id,
        ):
            raise errors.StudyPlanningAccessDenied(
                "counselor is not assigned to this student"
            )


class StudyPlanningBlockLookupService:
    def __init__(self, repo: StudyPlanRepo) -> None:
        self._repo = repo

    async def resolve_catalog_id(
        self,
        session: AsyncSession,
        *,
        block_id: UUID,
        student_id: UUID,
        started_at: datetime,
    ) -> UUID | None:
        catalog_id = await self._repo.resolve_study_block_catalog(
            session,
            block_id=domain.PlanBlockId(block_id),
            student_id=domain.StudentId(student_id),
            started_at=started_at,
        )
        return UUID(str(catalog_id)) if catalog_id is not None else None
