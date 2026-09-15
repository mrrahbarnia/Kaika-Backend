from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum, auto
from itertools import pairwise
from zoneinfo import ZoneInfo

from src.shared.const import AggregateRoot

from . import errors, events, types

TEHRAN_TIMEZONE = "Asia/Tehran"
TEHRAN = ZoneInfo(TEHRAN_TIMEZONE)


class PlanSource(StrEnum):
    SELF = auto()
    COUNSELOR = auto()


class TodoKind(StrEnum):
    WAKE_UP = auto()
    SLEEP = auto()
    OTHER = auto()


class BlockKind(StrEnum):
    ACTIVITY = auto()
    STUDY = auto()
    REVIEW = auto()
    VIDEO = auto()
    QUESTIONS = auto()
    QUESTION_REPORT = auto()


class ActivityType(StrEnum):
    SCHOOL = auto()
    CLASS = auto()
    BREAKFAST = auto()
    LUNCH = auto()
    DINNER = auto()
    REST = auto()
    OTHER = auto()


class StudyMaterial(StrEnum):
    TEXTBOOK = auto()
    SUPPLEMENTARY_BOOK_LESSON = auto()
    CLASS_NOTES = auto()


class QuestionType(StrEnum):
    TEST = auto()
    DESCRIPTIVE = auto()


class QuestionMode(StrEnum):
    EDUCATIONAL = auto()
    PRACTICE = auto()
    TIMED = auto()
    EXAM = auto()


class QuestionOrigin(StrEnum):
    SUPPLEMENTARY_BOOK_LESSON = auto()
    EXAM_QUESTIONS = auto()


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise errors.InvalidStudyPlan("study plan timestamps must be UTC")


def _validate_clock(value: time) -> None:
    if (value.tzinfo is not None) or (value.second != 0) or (value.microsecond != 0):
        raise errors.InvalidStudyPlan("plan clock values must use whole local minutes")


def resolve_todo_clock(plan_date: date, value: time) -> datetime:
    _validate_clock(value)
    return datetime.combine(plan_date, value, TEHRAN).astimezone(UTC)


def resolve_block_interval(
    plan_date: date, start_time: time, end_time: time
) -> tuple[datetime, datetime]:
    _validate_clock(start_time)
    _validate_clock(end_time)
    start_local = datetime.combine(plan_date, start_time, TEHRAN)
    end_date = (
        plan_date + timedelta(days=1)
        if end_time == time.min and start_time != time.min
        else plan_date
    )
    end_local = datetime.combine(end_date, end_time, TEHRAN)
    if start_local >= end_local:
        raise errors.InvalidStudyPlan(
            "blocks must not cross the Tehran target-date boundary"
        )
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def _cutoff_at(plan_date: date) -> datetime:
    return datetime.combine(plan_date, time.min, TEHRAN).astimezone(UTC)


def _assert_creator_and_future(
    *,
    creator_id: types.CreatorId,
    plan_date: date,
    actor_id: types.CreatorId,
    at: datetime,
) -> None:
    _validate_utc(at)

    if actor_id != creator_id:
        raise errors.StudyPlanModificationNotAllowed(
            "only the creator may modify this plan"
        )

    if at >= _cutoff_at(plan_date):
        raise errors.StudyPlanModificationNotAllowed()


@dataclass(frozen=True, kw_only=True)
class WakeUpTodo:
    todo_id: types.PlanTodoId
    scheduled_at: datetime

    def __post_init__(self) -> None:
        _validate_utc(self.scheduled_at)

    @property
    def kind(self) -> TodoKind:
        return TodoKind.WAKE_UP


@dataclass(frozen=True, kw_only=True)
class SleepTodo:
    todo_id: types.PlanTodoId
    scheduled_at: datetime

    def __post_init__(self) -> None:
        _validate_utc(self.scheduled_at)

    @property
    def kind(self) -> TodoKind:
        return TodoKind.SLEEP


@dataclass(frozen=True, kw_only=True)
class OtherTodo:
    todo_id: types.PlanTodoId
    text: str
    scheduled_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise errors.InvalidStudyPlan("other todo text must not be blank")

        if self.scheduled_at is not None:
            _validate_utc(self.scheduled_at)

    @property
    def kind(self) -> TodoKind:
        return TodoKind.OTHER


type PlanTodo = WakeUpTodo | SleepTodo | OtherTodo


@dataclass(frozen=True, kw_only=True)
class ActivityBlock:
    block_id: types.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    activity_type: ActivityType
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_block_interval(self.starts_at, self.ends_at)
        _validate_note(self.note)

    @property
    def kind(self) -> BlockKind:
        return BlockKind.ACTIVITY


@dataclass(frozen=True, kw_only=True)
class StudyBlock:
    block_id: types.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    catalog_id: types.CatalogId
    material: StudyMaterial
    resource_ids: tuple[types.ResourceId, ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_block_interval(self.starts_at, self.ends_at)
        _validate_note(self.note)
        _validate_resources(self.material, self.resource_ids)

    @property
    def kind(self) -> BlockKind:
        return BlockKind.STUDY


@dataclass(frozen=True, kw_only=True)
class ReviewBlock:
    block_id: types.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    catalog_id: types.CatalogId
    material: StudyMaterial
    resource_ids: tuple[types.ResourceId, ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_block_interval(self.starts_at, self.ends_at)
        _validate_note(self.note)
        _validate_resources(self.material, self.resource_ids)

    @property
    def kind(self) -> BlockKind:
        return BlockKind.REVIEW


@dataclass(frozen=True, kw_only=True)
class VideoBlock:
    block_id: types.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    catalog_id: types.CatalogId
    instructor_ids: tuple[types.InstructorId, ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_block_interval(self.starts_at, self.ends_at)
        _validate_note(self.note)
        _validate_unique_ids(self.instructor_ids, "video instructors must be unique")

    @property
    def kind(self) -> BlockKind:
        return BlockKind.VIDEO


@dataclass(frozen=True, kw_only=True)
class QuestionsBlock:
    block_id: types.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    catalog_id: types.CatalogId
    question_type: QuestionType
    question_mode: QuestionMode
    question_origin: QuestionOrigin
    suggested_question_count: int | None = None
    resource_ids: tuple[types.ResourceId, ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_block_interval(self.starts_at, self.ends_at)
        _validate_note(self.note)

        if (self.suggested_question_count is not None) and (
            self.suggested_question_count <= 0
        ):
            raise errors.InvalidStudyPlan("suggested question count must be positive")

        _validate_unique_ids(self.resource_ids, "question resources must be unique")
        if (self.question_origin is not QuestionOrigin.SUPPLEMENTARY_BOOK_LESSON) and (
            self.resource_ids
        ):
            raise errors.InvalidStudyPlan(
                "only supplementary-book questions accept resources"
            )

    @property
    def kind(self) -> BlockKind:
        return BlockKind.QUESTIONS


@dataclass(frozen=True, kw_only=True)
class QuestionReportBlock:
    block_id: types.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    questions_block_id: types.PlanBlockId
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_block_interval(self.starts_at, self.ends_at)
        _validate_note(self.note)

    @property
    def kind(self) -> BlockKind:
        return BlockKind.QUESTION_REPORT


type LearningBlock = StudyBlock | ReviewBlock | VideoBlock | QuestionsBlock
type MaterialBlock = StudyBlock | ReviewBlock
type PlanBlock = ActivityBlock | LearningBlock | QuestionReportBlock


def _validate_block_interval(starts_at: datetime, ends_at: datetime) -> None:
    _validate_utc(starts_at)
    _validate_utc(ends_at)

    if starts_at >= ends_at:
        raise errors.InvalidStudyPlan("block end must follow block start")


def _validate_note(note: str | None) -> None:
    if (note is not None) and (not note.strip()):
        raise errors.InvalidStudyPlan("block note must not be blank")


def _validate_unique_ids[T](values: tuple[T, ...], message: str) -> None:
    if len(values) != len(set(values)):
        raise errors.InvalidStudyPlan(message)


def _validate_resources(
    material: StudyMaterial, resource_ids: tuple[types.ResourceId, ...]
) -> None:
    _validate_unique_ids(resource_ids, "material resources must be unique")
    if (material is not StudyMaterial.SUPPLEMENTARY_BOOK_LESSON) and (resource_ids):
        raise errors.InvalidStudyPlan(
            "only supplementary-book material accepts resources"
        )


class StudyPlan(AggregateRoot):
    plan_id: types.PlanId
    student_id: types.StudentId
    source: PlanSource
    creator_id: types.CreatorId
    plan_date: date
    todos: tuple[PlanTodo, ...]
    blocks: tuple[PlanBlock, ...]
    revision: int
    created_at: datetime
    updated_at: datetime

    def __init__(
        self,
        *,
        plan_id: types.PlanId,
        student_id: types.StudentId,
        source: PlanSource,
        creator_id: types.CreatorId,
        plan_date: date,
        todos: tuple[PlanTodo, ...],
        blocks: tuple[PlanBlock, ...],
        created_at: datetime,
    ) -> None:
        super().__init__()
        self.validate_authorship(student_id, source, creator_id)
        self.validate_content(plan_date, todos, blocks)
        _validate_utc(created_at)
        self.plan_id = plan_id
        self.student_id = student_id
        self.source = source
        self.creator_id = creator_id
        self.plan_date = plan_date
        self.todos = todos
        self.blocks = blocks
        self.revision = 1
        self.created_at = created_at
        self.updated_at = created_at
        if student_id != created_at:
            self._record(
                events.StudyPlanCreated(
                    plan_id=plan_id,
                    student_id=student_id,
                    creator_id=creator_id,
                    plan_date=plan_date,
                    occurred_at=created_at,
                )
            )

    @classmethod
    def rehydrate(
        cls,
        *,
        plan_id: types.PlanId,
        student_id: types.StudentId,
        source: PlanSource,
        creator_id: types.CreatorId,
        plan_date: date,
        todos: tuple[PlanTodo, ...],
        blocks: tuple[PlanBlock, ...],
        revision: int,
        created_at: datetime,
        updated_at: datetime,
    ) -> "StudyPlan":
        cls.validate_authorship(student_id, source, creator_id)
        cls.validate_content(plan_date, todos, blocks)
        if revision < 1:
            raise errors.InvalidStudyPlan("revision must be positive")
        _validate_utc(created_at)
        _validate_utc(updated_at)
        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.plan_id = plan_id
        instance.student_id = student_id
        instance.source = source
        instance.creator_id = creator_id
        instance.plan_date = plan_date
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
        todos: tuple[PlanTodo, ...],
        blocks: tuple[PlanBlock, ...],
        at: datetime,
    ) -> None:
        self._assert_creator_and_future(actor_id, at)
        if expected_revision != self.revision:
            raise errors.StudyPlanRevisionConflict()
        self.validate_content(self.plan_date, todos, blocks)
        self.todos = todos
        self.blocks = blocks
        self.revision += 1
        self.updated_at = at
        self._record(
            events.StudyPlanRevised(
                plan_id=self.plan_id,
                student_id=self.student_id,
                creator_id=actor_id,
                revision=self.revision,
                occurred_at=at,
            )
        )

    def mark_deleted(self, *, actor_id: types.CreatorId, at: datetime) -> None:
        self._assert_creator_and_future(actor_id, at)
        self._record(
            events.StudyPlanDeleted(
                plan_id=self.plan_id,
                student_id=self.student_id,
                creator_id=actor_id,
                occurred_at=at,
            )
        )

    def assert_can_be_created(self, *, at: datetime) -> None:
        _validate_utc(at)
        if at >= self.cutoff_at:
            raise errors.StudyPlanModificationNotAllowed()

    @property
    def cutoff_at(self) -> datetime:
        return _cutoff_at(self.plan_date)

    def _assert_creator_and_future(
        self, actor_id: types.CreatorId, at: datetime
    ) -> None:
        _assert_creator_and_future(
            creator_id=self.creator_id,
            plan_date=self.plan_date,
            actor_id=actor_id,
            at=at,
        )

    @staticmethod
    def validate_authorship(
        student_id: types.StudentId, source: PlanSource, creator_id: types.CreatorId
    ) -> None:
        if (source is PlanSource.SELF) and (creator_id != student_id):
            raise errors.InvalidStudyPlan("self plan creator must be the student")

        if (source is PlanSource.COUNSELOR) and (creator_id == student_id):
            raise errors.InvalidStudyPlan(
                "counselor plan creator must differ from student"
            )

    @staticmethod
    def validate_content(
        plan_date: date,
        todos: tuple[PlanTodo, ...],
        blocks: tuple[PlanBlock, ...],
    ) -> None:
        if not todos and not blocks:
            raise errors.InvalidStudyPlan("a study plan requires a block or todo")

        fixed_todo_kinds = [
            todo.kind
            for todo in todos
            if todo.kind in (TodoKind.WAKE_UP, TodoKind.SLEEP)
        ]
        if len(fixed_todo_kinds) != len(set(fixed_todo_kinds)):
            raise errors.InvalidStudyPlan(
                "wake-up and sleep todos may occur at most once"
            )

        day_start = datetime.combine(plan_date, time.min, TEHRAN).astimezone(UTC)
        day_end = datetime.combine(
            plan_date + timedelta(days=1), time.min, TEHRAN
        ).astimezone(UTC)

        if any(
            (todo.scheduled_at is not None)
            and (not day_start <= todo.scheduled_at < day_end)
            for todo in todos
        ):
            raise errors.InvalidStudyPlan(
                "todo times must be within the Tehran target date"
            )

        ordered_blocks = tuple(sorted(blocks, key=lambda item: item.starts_at))
        if ordered_blocks != blocks:
            raise errors.InvalidStudyPlan("blocks must be ordered by start time")

        if any(
            (block.starts_at < day_start) or (block.ends_at > day_end)
            for block in blocks
        ):
            raise errors.InvalidStudyPlan(
                "blocks must be within the Tehran target date"
            )

        questions = {
            block.block_id: block
            for block in blocks
            if isinstance(block, QuestionsBlock)
        }
        report_targets: list[types.PlanBlockId] = []
        for block in blocks:
            if not isinstance(block, QuestionReportBlock):
                continue
            target = questions.get(block.questions_block_id)
            if target is None:
                raise errors.InvalidStudyPlan(
                    "question report must reference a questions block in the plan"
                )
            if block.starts_at < target.ends_at:
                raise errors.InvalidStudyPlan(
                    "question report must start after its questions block ends"
                )
            report_targets.append(block.questions_block_id)
        if len(report_targets) != len(set(report_targets)):
            raise errors.InvalidStudyPlan(
                "a questions block may have at most one question report"
            )

        for previous, following in pairwise(blocks):
            if previous.ends_at > following.starts_at:
                raise errors.InvalidStudyPlan("blocks must not overlap")


class StudyPlanReplacementCandidate(AggregateRoot):
    def __init__(
        self,
        *,
        plan_id: types.PlanId,
        student_id: types.StudentId,
        source: PlanSource,
        creator_id: types.CreatorId,
        plan_date: date,
        revision: int,
        created_at: datetime,
        updated_at: datetime,
    ) -> None:
        super().__init__()
        StudyPlan.validate_authorship(student_id, source, creator_id)
        if revision < 1:
            raise errors.InvalidStudyPlan("revision must be positive")
        _validate_utc(created_at)
        _validate_utc(updated_at)
        self.plan_id = plan_id
        self.student_id = student_id
        self.source = source
        self.creator_id = creator_id
        self.plan_date = plan_date
        self.revision = revision
        self.created_at = created_at
        self.updated_at = updated_at

    def revise(
        self,
        *,
        actor_id: types.CreatorId,
        expected_revision: int,
        todos: tuple[PlanTodo, ...],
        blocks: tuple[PlanBlock, ...],
        at: datetime,
    ) -> StudyPlan:
        _assert_creator_and_future(
            creator_id=self.creator_id,
            plan_date=self.plan_date,
            actor_id=actor_id,
            at=at,
        )
        if expected_revision != self.revision:
            raise errors.StudyPlanRevisionConflict()
        StudyPlan.validate_content(self.plan_date, todos, blocks)
        revised = StudyPlan.rehydrate(
            plan_id=self.plan_id,
            student_id=self.student_id,
            source=self.source,
            creator_id=self.creator_id,
            plan_date=self.plan_date,
            todos=todos,
            blocks=blocks,
            revision=self.revision + 1,
            created_at=self.created_at,
            updated_at=at,
        )
        self._record(
            events.StudyPlanRevised(
                plan_id=self.plan_id,
                student_id=self.student_id,
                creator_id=actor_id,
                revision=revised.revision,
                occurred_at=at,
            )
        )
        return revised

    @property
    def cutoff_at(self) -> datetime:
        return _cutoff_at(self.plan_date)


class StudyPlanDeletionCandidate(AggregateRoot):
    def __init__(
        self,
        *,
        plan_id: types.PlanId,
        student_id: types.StudentId,
        source: PlanSource,
        creator_id: types.CreatorId,
        plan_date: date,
    ) -> None:
        super().__init__()
        StudyPlan.validate_authorship(student_id, source, creator_id)
        self.plan_id = plan_id
        self.student_id = student_id
        self.source = source
        self.creator_id = creator_id
        self.plan_date = plan_date

    def mark_deleted(self, *, actor_id: types.CreatorId, at: datetime) -> None:
        _assert_creator_and_future(
            creator_id=self.creator_id,
            plan_date=self.plan_date,
            actor_id=actor_id,
            at=at,
        )
        self._record(
            events.StudyPlanDeleted(
                plan_id=self.plan_id,
                student_id=self.student_id,
                creator_id=actor_id,
                occurred_at=at,
            )
        )

    @property
    def cutoff_at(self) -> datetime:
        return _cutoff_at(self.plan_date)
