from collections.abc import Callable
from datetime import UTC, datetime
from typing import assert_never
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.modules.learning_directory.application import (
    CatalogItemLookup,
    DirectoryReferenceLookup,
)

from .. import domain
from ..infra import FavoriteStudyPlanRepo
from . import errors
from .models import (
    ActivityBlockInput,
    ActorContext,
    BlockInput,
    FavoriteBlockView,
    FavoritePlanSummaryView,
    FavoritePlanView,
    FavoriteScheduleInput,
    FavoriteTodoView,
    OtherTodoInput,
    ReplaceFavoriteCommand,
    ReviewBlockInput,
    SleepTodoInput,
    StudyBlockInput,
    TodoInput,
    VideoBlockInput,
    WakeUpTodoInput,
)


def _now() -> datetime:
    return datetime.now(UTC)


class FavoriteStudyPlanService:
    def __init__(
        self,
        *,
        repo: FavoriteStudyPlanRepo,
        session_maker: async_sessionmaker[AsyncSession],
        catalog_lookup: CatalogItemLookup,
        reference_lookup: DirectoryReferenceLookup,
        outbox_writer: OutboxWriter,
        max_favorite_plans: int,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._catalog_lookup = catalog_lookup
        self._reference_lookup = reference_lookup
        self._outbox_writer = outbox_writer
        self._clock = clock or _now
        self._max_favorite_plans = max_favorite_plans

    async def create(
        self, actor: ActorContext, schedule: FavoriteScheduleInput
    ) -> FavoritePlanView:
        at = self._clock()
        todos = self._todos(schedule.todos)
        blocks = self._blocks(schedule.blocks)
        plan = domain.FavoriteStudyPlan(
            favorite_plan_id=domain.FavoritePlanId(uuid7()),
            owner_id=domain.CreatorId(actor.user_id),
            name=schedule.name,
            todos=todos,
            blocks=blocks,
            created_at=at,
        )
        async with self._session_maker.begin() as session:
            await self._validate_references(session, blocks)
            if not await self._repo.reserve_owner_slot(
                session, plan.owner_id, self._max_favorite_plans
            ):
                raise errors.FavoriteStudyPlanLimitReached()

            await self._repo.add(session, plan)

        return self._view(plan)

    async def list(self, actor: ActorContext) -> tuple[FavoritePlanSummaryView, ...]:
        async with self._session_maker.begin() as session:
            plans = await self._repo.list_for_owner(
                session, domain.CreatorId(actor.user_id)
            )

        return tuple(
            FavoritePlanSummaryView(
                favorite_plan_id=plan.favorite_plan_id,
                owner_id=plan.owner_id,
                name=plan.name,
                revision=plan.revision,
                created_at=plan.created_at,
                updated_at=plan.updated_at,
            )
            for plan in plans
        )

    async def get(
        self, actor: ActorContext, plan_id: domain.FavoritePlanId
    ) -> FavoritePlanView:
        async with self._session_maker.begin() as session:
            plan = await self._repo.get_by_id(session, plan_id)
        if plan is None:
            raise errors.FavoriteStudyPlanNotFound()

        self._require_owner(actor, plan)
        return self._view(plan)

    async def replace(
        self,
        actor: ActorContext,
        plan_id: domain.FavoritePlanId,
        command: ReplaceFavoriteCommand,
    ) -> FavoritePlanView:
        todos = self._todos(command.todos)
        blocks = self._blocks(command.blocks)
        async with self._session_maker.begin() as session:
            plan = await self._repo.get_by_id(session, plan_id)
            if plan is None:
                raise errors.FavoriteStudyPlanNotFound()

            self._require_owner(actor, plan)
            await self._validate_references(session, blocks)
            plan.revise(
                actor_id=domain.CreatorId(actor.user_id),
                expected_revision=command.expected_revision,
                name=command.name,
                todos=todos,
                blocks=blocks,
                at=self._clock(),
            )
            if not await self._repo.update(session, plan, command.expected_revision):
                raise domain.StudyPlanRevisionConflict()

        return self._view(plan)

    async def delete(self, actor: ActorContext, plan_id: domain.FavoritePlanId) -> None:
        async with self._session_maker.begin() as session:
            plan = await self._repo.get_by_id(session, plan_id)
            if plan is None:
                raise errors.FavoriteStudyPlanNotFound()
            self._require_owner(actor, plan)
            plan.mark_deleted(
                actor_id=domain.CreatorId(actor.user_id), at=self._clock()
            )
            if not await self._repo.delete(
                session, plan_id, domain.CreatorId(actor.user_id)
            ):
                raise errors.FavoriteStudyPlanNotFound()

    @staticmethod
    def _require_owner(actor: ActorContext, plan: domain.FavoriteStudyPlan) -> None:
        if actor.user_id != plan.owner_id:
            raise errors.StudyPlanningAccessDenied(
                "only the favorite owner may access it"
            )

    @staticmethod
    def _todos(inputs: tuple[TodoInput, ...]) -> tuple[domain.FavoriteTodo, ...]:
        values: list[domain.FavoriteTodo] = []
        for item in inputs:
            todo_id = domain.FavoritePlanTodoId(uuid7())
            match item:
                case WakeUpTodoInput() as wake:
                    values.append(
                        domain.FavoriteTodo(
                            todo_id=todo_id,
                            kind=domain.TodoKind.WAKE_UP,
                            time=wake.time,
                        )
                    )
                case SleepTodoInput() as sleep:
                    values.append(
                        domain.FavoriteTodo(
                            todo_id=todo_id, kind=domain.TodoKind.SLEEP, time=sleep.time
                        )
                    )
                case OtherTodoInput() as other:
                    values.append(
                        domain.FavoriteTodo(
                            todo_id=todo_id,
                            kind=domain.TodoKind.OTHER,
                            time=other.time,
                            text=other.text,
                        )
                    )
                case _:
                    assert_never(item)
        return tuple(values)

    @staticmethod
    def _blocks(inputs: tuple[BlockInput, ...]) -> tuple[domain.FavoriteBlock, ...]:
        ids = [domain.FavoritePlanBlockId(uuid7()) for _ in inputs]
        result: list[domain.FavoriteBlock] = []
        for item, block_id in zip(inputs, ids, strict=True):
            if isinstance(item, ActivityBlockInput):
                result.append(
                    domain.FavoriteBlock(
                        block_id=block_id,
                        kind=domain.BlockKind.ACTIVITY,
                        start_time=item.start_time,
                        end_time=item.end_time,
                        activity_type=item.activity_type,
                        note=item.note,
                    )
                )
            elif isinstance(item, StudyBlockInput):
                result.append(
                    domain.FavoriteBlock(
                        block_id=block_id,
                        kind=domain.BlockKind.STUDY,
                        start_time=item.start_time,
                        end_time=item.end_time,
                        catalog_id=item.catalog_id,
                        material=item.material,
                        resource_ids=item.resource_ids,
                        note=item.note,
                    )
                )
            elif isinstance(item, ReviewBlockInput):
                result.append(
                    domain.FavoriteBlock(
                        block_id=block_id,
                        kind=domain.BlockKind.REVIEW,
                        start_time=item.start_time,
                        end_time=item.end_time,
                        catalog_id=item.catalog_id,
                        material=item.material,
                        resource_ids=item.resource_ids,
                        note=item.note,
                    )
                )
            elif isinstance(item, VideoBlockInput):
                result.append(
                    domain.FavoriteBlock(
                        block_id=block_id,
                        kind=domain.BlockKind.VIDEO,
                        start_time=item.start_time,
                        end_time=item.end_time,
                        catalog_id=item.catalog_id,
                        instructor_ids=item.instructor_ids,
                        note=item.note,
                    )
                )
            else:
                result.append(
                    domain.FavoriteBlock(
                        block_id=block_id,
                        kind=domain.BlockKind.QUESTIONS,
                        start_time=item.start_time,
                        end_time=item.end_time,
                        catalog_id=item.catalog_id,
                        question_type=item.question_type,
                        question_mode=item.question_mode,
                        question_origin=item.question_origin,
                        suggested_question_count=item.suggested_question_count,
                        resource_ids=item.resource_ids,
                        note=item.note,
                    )
                )
        return tuple(result)

    async def _validate_references(
        self, session: AsyncSession, blocks: tuple[domain.FavoriteBlock, ...]
    ) -> None:
        catalog_ids = frozenset(
            UUID(str(block.catalog_id))
            for block in blocks
            if block.catalog_id is not None
        )
        if (
            await self._catalog_lookup.active_ids(
                session, catalog_ids, allowed_types=frozenset({"section"})
            )
            != catalog_ids
        ):
            raise errors.StudyPlanCatalogNotFound()

        resource_ids = frozenset(
            UUID(str(item)) for block in blocks for item in block.resource_ids
        )
        if (
            await self._reference_lookup.active_resource_ids(session, resource_ids)
            != resource_ids
        ):
            raise errors.StudyPlanDirectoryReferenceNotFound()

        instructor_ids = frozenset(
            UUID(str(item)) for block in blocks for item in block.instructor_ids
        )
        if (
            await self._reference_lookup.active_instructor_ids(session, instructor_ids)
            != instructor_ids
        ):
            raise errors.StudyPlanDirectoryReferenceNotFound()

    @staticmethod
    def _view(plan: domain.FavoriteStudyPlan) -> FavoritePlanView:
        return FavoritePlanView(
            favorite_plan_id=plan.favorite_plan_id,
            owner_id=plan.owner_id,
            name=plan.name,
            revision=plan.revision,
            created_at=plan.created_at,
            updated_at=plan.updated_at,
            todos=tuple(
                FavoriteTodoView(
                    todo_id=item.todo_id, kind=item.kind, time=item.time, text=item.text
                )
                for item in plan.todos
            ),
            blocks=tuple(
                FavoriteBlockView(
                    block_id=item.block_id,
                    kind=item.kind,
                    start_time=item.start_time,
                    end_time=item.end_time,
                    activity_type=item.activity_type,
                    catalog_id=item.catalog_id,
                    material=item.material,
                    question_type=item.question_type,
                    question_mode=item.question_mode,
                    question_origin=item.question_origin,
                    suggested_question_count=item.suggested_question_count,
                    resource_ids=item.resource_ids,
                    instructor_ids=item.instructor_ids,
                    note=item.note,
                )
                for item in plan.blocks
            ),
        )
