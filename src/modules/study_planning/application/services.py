from collections.abc import Callable
from datetime import UTC, date, datetime, time
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.learning_directory.application import CatalogItemLookup
from src.shared.const import DBLock

from .. import domain
from ..infra import StudyPlanRepo
from . import errors
from .models import (
    ActivityBlockInput,
    ActorContext,
    BlockInput,
    PlanScheduleInput,
    ReplacePlanCommand,
    StudyBlockInput,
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
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._counselor_lookup = counselor_lookup
        self._catalog_lookup = catalog_lookup
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._clock = clock or utc_now

    async def create_self(
        self, actor: ActorContext, schedule: PlanScheduleInput
    ) -> domain.PlanId:
        if not actor.is_student:
            raise errors.StudyPlanningAccessDenied("a student account is required")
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
    ) -> domain.PlanId:
        if not actor.is_counselor:
            raise errors.StudyPlanningAccessDenied("a counselor account is required")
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
    ) -> None:
        at = self._clock()
        async with self._session_maker.begin() as session:
            plan = await self._required_locked(session, plan_id)
            await self._require_plan_creator_access(session, actor, plan)
            wake_at, sleep_at = domain.resolve_schedule_window(
                plan.plan_date, command.wake_time, command.sleep_time
            )
            blocks = self._blocks(
                plan.plan_date, command.wake_time, command.blocks
            )
            domain.StudyPlan.validate_schedule(wake_at, sleep_at, blocks)
            await self._validate_catalogs(session, blocks)
            plan.revise(
                actor_id=domain.CreatorId(actor.user_id),
                expected_revision=command.expected_revision,
                wake_at=wake_at,
                sleep_at=sleep_at,
                blocks=blocks,
                at=at,
            )
            await self._repo.update(session, plan)
            await self._outbox_writer.write(
                session=session, events=plan.collect_events(), schema_version=1
            )

    async def delete(self, actor: ActorContext, plan_id: domain.PlanId) -> None:
        at = self._clock()
        async with self._session_maker.begin() as session:
            plan = await self._required_locked(session, plan_id)
            await self._require_plan_creator_access(session, actor, plan)
            plan.mark_deleted(actor_id=domain.CreatorId(actor.user_id), at=at)
            await self._repo.delete(session, plan_id)
            await self._outbox_writer.write(
                session=session, events=plan.collect_events(), schema_version=1
            )

    async def _create(
        self,
        *,
        actor: ActorContext,
        student_id: domain.StudentId,
        source: domain.PlanSource,
        schedule: PlanScheduleInput,
    ) -> domain.PlanId:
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
    ) -> domain.PlanId:
        at = self._clock()
        wake_at, sleep_at = domain.resolve_schedule_window(
            schedule.plan_date, schedule.wake_time, schedule.sleep_time
        )
        blocks = self._blocks(
            schedule.plan_date, schedule.wake_time, schedule.blocks
        )
        plan = domain.StudyPlan(
            plan_id=domain.PlanId(uuid7()),
            student_id=student_id,
            source=source,
            creator_id=domain.CreatorId(actor.user_id),
            plan_date=schedule.plan_date,
            wake_at=wake_at,
            sleep_at=sleep_at,
            blocks=blocks,
            created_at=at,
        )
        plan.assert_can_be_created(at=at)
        await self._validate_catalogs(session, blocks)
        await self._repo.add(session, plan)
        await self._outbox_writer.write(
            session=session, events=plan.collect_events(), schema_version=1
        )
        return plan.plan_id

    @staticmethod
    def _blocks(
        plan_date: date, wake_time: time, inputs: tuple[BlockInput, ...]
    ) -> tuple[domain.PlanBlock, ...]:
        blocks: list[domain.PlanBlock] = []
        for item in inputs:
            block_id = domain.PlanBlockId(uuid7())
            starts_at = domain.resolve_block_clock(
                plan_date, wake_time, item.start_time
            )
            ends_at = domain.resolve_block_clock(
                plan_date, wake_time, item.end_time
            )
            if isinstance(item, ActivityBlockInput):
                blocks.append(
                    domain.ActivityBlock(
                        block_id=block_id,
                        starts_at=starts_at,
                        ends_at=ends_at,
                        activity_type=item.activity_type,
                        note=item.note,
                    )
                )
            elif isinstance(item, StudyBlockInput):
                blocks.append(
                    domain.StudyBlock(
                        block_id=block_id,
                        starts_at=starts_at,
                        ends_at=ends_at,
                        catalog_id=item.catalog_id,
                        study_method=item.study_method,
                        study_material=item.study_material,
                        question_type=item.question_type,
                    )
                )
            else:
                raise TypeError("unsupported study plan block input")
        return tuple(blocks)

    async def _validate_catalogs(
        self, session: AsyncSession, blocks: tuple[domain.PlanBlock, ...]
    ) -> None:
        catalog_ids = frozenset(
            UUID(str(block.catalog_id))
            for block in blocks
            if isinstance(block, domain.StudyBlock)
        )
        active = await self._catalog_lookup.active_ids(session, catalog_ids)
        if active != catalog_ids:
            raise errors.StudyPlanCatalogNotFound()

    async def _required_locked(
        self, session: AsyncSession, plan_id: domain.PlanId
    ) -> domain.StudyPlan:
        plan = await self._repo.get_by_id(
            session, plan_id, db_lock=DBLock(is_active=True)
        )
        if plan is None:
            raise errors.StudyPlanNotFound()
        return plan

    async def _require_plan_creator_access(
        self,
        session: AsyncSession,
        actor: ActorContext,
        plan: domain.StudyPlan,
    ) -> None:
        if actor.user_id != plan.creator_id:
            raise errors.StudyPlanningAccessDenied("only the creator may modify this plan")
        if plan.source is domain.PlanSource.SELF and not actor.is_student:
            raise errors.StudyPlanningAccessDenied()
        if plan.source is domain.PlanSource.COUNSELOR:
            if not actor.is_counselor:
                raise errors.StudyPlanningAccessDenied()
            await self._require_assignment(session, actor.user_id, plan.student_id)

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
