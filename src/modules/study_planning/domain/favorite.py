from dataclasses import dataclass
from datetime import datetime
from datetime import time as ClockTime
from itertools import pairwise
from uuid import UUID

from src.shared.const import AggregateRoot

from . import errors, types
from .plan import (
    ActivityType,
    BlockKind,
    QuestionMode,
    QuestionOrigin,
    QuestionType,
    StudyMaterial,
    TodoKind,
)


def _clock(value: ClockTime) -> None:
    if value.tzinfo is not None or value.second != 0 or value.microsecond != 0:
        raise errors.InvalidStudyPlan(
            "favorite plan clock values must use whole local minutes"
        )


def _utc(value: datetime) -> None:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise errors.InvalidStudyPlan("favorite plan timestamps must be UTC")


@dataclass(frozen=True, kw_only=True)
class FavoriteTodo:
    todo_id: types.FavoritePlanTodoId
    kind: TodoKind
    time: ClockTime | None = None
    text: str | None = None

    def __post_init__(self) -> None:
        if self.kind in (TodoKind.WAKE_UP, TodoKind.SLEEP):
            if self.time is None:
                raise errors.InvalidStudyPlan("fixed favorite todos require a time")
            _clock(self.time)
            if self.text is not None:
                raise errors.InvalidStudyPlan("fixed favorite todos cannot have text")
        elif self.kind is TodoKind.OTHER:
            if self.text is None or not self.text.strip():
                raise errors.InvalidStudyPlan("other todo text must not be blank")
            if self.time is not None:
                _clock(self.time)
        else:
            raise errors.InvalidStudyPlan("favorite todo kind is invalid")


@dataclass(frozen=True, kw_only=True)
class FavoriteBlock:
    block_id: types.FavoritePlanBlockId
    kind: BlockKind
    start_time: ClockTime
    end_time: ClockTime
    activity_type: ActivityType | None = None
    catalog_id: types.CatalogId | None = None
    material: StudyMaterial | None = None
    question_type: QuestionType | None = None
    question_mode: QuestionMode | None = None
    question_origin: QuestionOrigin | None = None
    suggested_question_count: int | None = None
    resource_ids: tuple[types.ResourceId, ...] = ()
    instructor_ids: tuple[types.InstructorId, ...] = ()
    questions_block_id: types.FavoritePlanBlockId | None = None
    client_reference_id: UUID | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        _clock(self.start_time)
        _clock(self.end_time)
        if self.start_time == self.end_time:
            raise errors.InvalidStudyPlan(
                "favorite blocks must have a positive duration"
            )
        if self.note is not None and not self.note.strip():
            raise errors.InvalidStudyPlan("favorite block note must not be blank")
        if (
            self.suggested_question_count is not None
            and self.suggested_question_count <= 0
        ):
            raise errors.InvalidStudyPlan("suggested question count must be positive")
        if len(set(self.resource_ids)) != len(self.resource_ids):
            raise errors.InvalidStudyPlan("favorite resources must be unique")
        if len(set(self.instructor_ids)) != len(self.instructor_ids):
            raise errors.InvalidStudyPlan("favorite instructors must be unique")
        if self.kind is BlockKind.ACTIVITY:
            if (
                self.activity_type is None
                or self.catalog_id is not None
                or self.material is not None
                or self.question_type is not None
                or self.question_mode is not None
                or self.question_origin is not None
                or self.suggested_question_count is not None
                or self.questions_block_id is not None
                or self.resource_ids
                or self.instructor_ids
                or self.client_reference_id is not None
            ):
                raise errors.InvalidStudyPlan(
                    "activity favorite block detail is invalid"
                )
        elif self.kind in (BlockKind.STUDY, BlockKind.REVIEW):
            if (
                self.activity_type is not None
                or self.catalog_id is None
                or self.material is None
                or self.question_type is not None
                or self.question_mode is not None
                or self.question_origin is not None
                or self.suggested_question_count is not None
                or self.questions_block_id is not None
                or self.instructor_ids
                or self.client_reference_id is not None
            ):
                raise errors.InvalidStudyPlan(
                    "learning favorite block detail is invalid"
                )
            if (
                self.material is not StudyMaterial.SUPPLEMENTARY_BOOK_LESSON
                and self.resource_ids
            ):
                raise errors.InvalidStudyPlan(
                    "only supplementary-book favorites accept resources"
                )
        elif self.kind is BlockKind.VIDEO:
            if (
                self.activity_type is not None
                or self.catalog_id is None
                or self.material is not None
                or self.question_type is not None
                or self.question_mode is not None
                or self.question_origin is not None
                or self.suggested_question_count is not None
                or self.questions_block_id is not None
                or self.resource_ids
                or self.client_reference_id is not None
            ):
                raise errors.InvalidStudyPlan("video favorite block detail is invalid")
        elif self.kind is BlockKind.QUESTIONS:
            if (
                self.activity_type is not None
                or self.catalog_id is None
                or self.material is not None
                or self.question_type is None
                or self.question_mode is None
                or self.question_origin is None
                or self.questions_block_id is not None
                or self.instructor_ids
            ):
                raise errors.InvalidStudyPlan(
                    "question favorite block detail is invalid"
                )
            if (
                self.question_origin is not QuestionOrigin.SUPPLEMENTARY_BOOK_LESSON
                and self.resource_ids
            ):
                raise errors.InvalidStudyPlan(
                    "only supplementary-book questions accept resources"
                )
        elif self.kind is BlockKind.QUESTION_REPORT:
            if (
                self.activity_type is not None
                or self.catalog_id is not None
                or self.material is not None
                or self.question_type is not None
                or self.question_mode is not None
                or self.question_origin is not None
                or self.suggested_question_count is not None
                or self.questions_block_id is None
                or self.resource_ids
                or self.instructor_ids
                or self.client_reference_id is not None
            ):
                raise errors.InvalidStudyPlan(
                    "question report favorite must reference questions"
                )
        else:
            raise errors.InvalidStudyPlan("favorite block kind is invalid")


class FavoriteStudyPlan(AggregateRoot):
    favorite_plan_id: types.FavoritePlanId
    owner_id: types.CreatorId
    name: str
    todos: tuple[FavoriteTodo, ...]
    blocks: tuple[FavoriteBlock, ...]
    revision: int
    created_at: datetime
    updated_at: datetime

    def __init__(
        self,
        *,
        favorite_plan_id: types.FavoritePlanId,
        owner_id: types.CreatorId,
        name: str,
        todos: tuple[FavoriteTodo, ...],
        blocks: tuple[FavoriteBlock, ...],
        created_at: datetime,
    ) -> None:
        super().__init__()
        self._validate_name(name)
        self.validate_content(todos, blocks)
        _utc(created_at)
        self.favorite_plan_id = favorite_plan_id
        self.owner_id = owner_id
        self.name = name.strip()
        self.todos = todos
        self.blocks = blocks
        self.revision = 1
        self.created_at = created_at
        self.updated_at = created_at

    @classmethod
    def rehydrate(
        cls,
        *,
        favorite_plan_id: types.FavoritePlanId,
        owner_id: types.CreatorId,
        name: str,
        todos: tuple[FavoriteTodo, ...],
        blocks: tuple[FavoriteBlock, ...],
        revision: int,
        created_at: datetime,
        updated_at: datetime,
    ) -> "FavoriteStudyPlan":
        cls._validate_name(name)
        cls.validate_content(todos, blocks)
        if revision < 1:
            raise errors.InvalidStudyPlan("favorite revision must be positive")

        _utc(created_at)
        _utc(updated_at)
        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.favorite_plan_id = favorite_plan_id
        instance.owner_id = owner_id
        instance.name = name
        instance.todos = todos
        instance.blocks = blocks
        instance.revision = revision
        instance.created_at = created_at
        instance.updated_at = updated_at
        return instance

    def revise(
        self,
        *,
        actor_id: types.CreatorId,
        expected_revision: int,
        name: str,
        todos: tuple[FavoriteTodo, ...],
        blocks: tuple[FavoriteBlock, ...],
        at: datetime,
    ) -> None:
        if actor_id != self.owner_id:
            raise errors.StudyPlanModificationNotAllowed(
                "only the favorite owner may modify it"
            )

        if expected_revision != self.revision:
            raise errors.StudyPlanRevisionConflict()

        _utc(at)
        self._validate_name(name)
        self.validate_content(todos, blocks)
        self.name = name.strip()
        self.todos = todos
        self.blocks = blocks
        self.revision += 1
        self.updated_at = at

    def mark_deleted(self, *, actor_id: types.CreatorId, at: datetime) -> None:
        if actor_id != self.owner_id:
            raise errors.StudyPlanModificationNotAllowed(
                "only the favorite owner may delete it"
            )
        _utc(at)

    @staticmethod
    def _validate_name(name: str) -> None:
        if not name.strip() or len(name.strip()) > 100:
            raise errors.InvalidStudyPlan(
                "favorite plan name must be 1 to 100 characters"
            )

    @staticmethod
    def validate_content(
        todos: tuple[FavoriteTodo, ...], blocks: tuple[FavoriteBlock, ...]
    ) -> None:
        if (not todos) and (not blocks):
            raise errors.InvalidStudyPlan("a favorite plan requires a block or todo")

        fixed = [
            todo.kind
            for todo in todos
            if todo.kind in (TodoKind.WAKE_UP, TodoKind.SLEEP)
        ]
        if len(fixed) != len(set(fixed)):
            raise errors.InvalidStudyPlan(
                "wake-up and sleep todos may occur at most once"
            )

        ordered_blocks = tuple(sorted(blocks, key=lambda block: block.start_time))
        if ordered_blocks != blocks:
            raise errors.InvalidStudyPlan(
                "favorite blocks must be ordered by start time"
            )

        for previous, following in pairwise(blocks):
            previous_end = (
                24 * 60
                if previous.end_time == ClockTime.min
                else previous.end_time.hour * 60 + previous.end_time.minute
            )
            following_start = (
                following.start_time.hour * 60 + following.start_time.minute
            )
            previous_start = previous.start_time.hour * 60 + previous.start_time.minute
            if (previous_end <= previous_start) or (previous_end > following_start):
                raise errors.InvalidStudyPlan("favorite blocks must not overlap")

        questions = {
            block.block_id: block
            for block in blocks
            if block.kind is BlockKind.QUESTIONS
        }
        refs: set[types.FavoritePlanBlockId] = set()
        for block in blocks:
            if block.kind is not BlockKind.QUESTION_REPORT:
                continue
            target_id = block.questions_block_id
            if target_id is None:
                raise errors.InvalidStudyPlan(
                    "question report favorite reference was not found"
                )

            target = questions.get(target_id)
            if target is None:
                raise errors.InvalidStudyPlan(
                    "question report favorite reference was not found"
                )

            target_end = (
                24 * 60
                if target.end_time == ClockTime.min
                else target.end_time.hour * 60 + target.end_time.minute
            )
            report_start = block.start_time.hour * 60 + block.start_time.minute
            if (report_start < target_end) or (target_id in refs):
                raise errors.InvalidStudyPlan(
                    "question report favorite timing or duplication is invalid"
                )

            refs.add(target_id)
