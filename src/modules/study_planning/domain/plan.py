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


class BlockKind(StrEnum):
    ACTIVITY = auto()
    STUDY = auto()


class ActivityType(StrEnum):
    SCHOOL = auto()
    CLASS = auto()
    BREAKFAST = auto()
    LUNCH = auto()
    DINNER = auto()
    REST = auto()
    OTHER = auto()


class StudyMethod(StrEnum):
    STUDY = auto()
    REVIEW = auto()
    VIDEO = auto()
    QUESTIONS = auto()


class StudyMaterial(StrEnum):
    TEXTBOOK = auto()
    SUPPLEMENTARY_BOOK_LESSON = auto()
    CLASS_NOTES = auto()


class QuestionType(StrEnum):
    MULTIPLE_CHOICE = auto()
    DESCRIPTIVE = auto()


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise errors.InvalidStudyPlan("study plan timestamps must be UTC")


def _validate_clock(value: time) -> None:
    if value.tzinfo is not None or value.second != 0 or value.microsecond != 0:
        raise errors.InvalidStudyPlan("plan clock values must use whole local minutes")


def resolve_schedule_window(
    plan_date: date, wake_time: time, sleep_time: time
) -> tuple[datetime, datetime]:
    _validate_clock(wake_time)
    _validate_clock(sleep_time)
    if wake_time == sleep_time:
        raise errors.InvalidStudyPlan("wake and sleep times must differ")
    wake_local = datetime.combine(plan_date, wake_time, TEHRAN)
    sleep_date = plan_date + timedelta(days=1) if sleep_time < wake_time else plan_date
    sleep_local = datetime.combine(sleep_date, sleep_time, TEHRAN)
    return wake_local.astimezone(UTC), sleep_local.astimezone(UTC)


def resolve_block_clock(plan_date: date, wake_time: time, value: time) -> datetime:
    _validate_clock(value)
    wake_local = datetime.combine(plan_date, wake_time, TEHRAN)
    candidate = datetime.combine(plan_date, value, TEHRAN)
    if candidate < wake_local:
        candidate += timedelta(days=1)
    return candidate.astimezone(UTC)


@dataclass(frozen=True, kw_only=True)
class ActivityBlock:
    block_id: types.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    activity_type: ActivityType
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_block_interval(self.starts_at, self.ends_at)
        if self.activity_type is not ActivityType.OTHER and self.note is not None:
            raise errors.InvalidStudyPlan("only other activities accept a note")
        if self.note is not None and not self.note.strip():
            raise errors.InvalidStudyPlan("activity note must not be blank")

    @property
    def kind(self) -> BlockKind:
        return BlockKind.ACTIVITY


@dataclass(frozen=True, kw_only=True)
class StudyBlock:
    block_id: types.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    catalog_id: types.CatalogId
    study_method: StudyMethod
    study_material: StudyMaterial | None = None
    question_type: QuestionType | None = None

    def __post_init__(self) -> None:
        _validate_block_interval(self.starts_at, self.ends_at)
        if self.study_method in (StudyMethod.STUDY, StudyMethod.REVIEW):
            if self.study_material is None or self.question_type is not None:
                raise errors.InvalidStudyPlan("study or review requires a material")
        elif self.study_method is StudyMethod.QUESTIONS:
            if self.question_type is None or self.study_material is not None:
                raise errors.InvalidStudyPlan("questions require a question type")
        elif self.study_material is not None or self.question_type is not None:
            raise errors.InvalidStudyPlan("video accepts no subtype")

    @property
    def kind(self) -> BlockKind:
        return BlockKind.STUDY


type PlanBlock = ActivityBlock | StudyBlock


def _validate_block_interval(starts_at: datetime, ends_at: datetime) -> None:
    _validate_utc(starts_at)
    _validate_utc(ends_at)
    if starts_at >= ends_at:
        raise errors.InvalidStudyPlan("block end must follow block start")


class StudyPlan(AggregateRoot):
    def __init__(
        self,
        *,
        plan_id: types.PlanId,
        student_id: types.StudentId,
        source: PlanSource,
        creator_id: types.CreatorId,
        plan_date: date,
        wake_at: datetime,
        sleep_at: datetime,
        blocks: tuple[PlanBlock, ...],
        created_at: datetime,
    ) -> None:
        super().__init__()
        self._validate_authorship(student_id, source, creator_id)
        self.validate_schedule(wake_at, sleep_at, blocks)
        _validate_utc(created_at)
        self.plan_id = plan_id
        self.student_id = student_id
        self.source = source
        self.creator_id = creator_id
        self.plan_date = plan_date
        self.timezone = TEHRAN_TIMEZONE
        self.wake_at = wake_at
        self.sleep_at = sleep_at
        self.blocks = blocks
        self.revision = 1
        self.created_at = created_at
        self.updated_at = created_at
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
        wake_at: datetime,
        sleep_at: datetime,
        blocks: tuple[PlanBlock, ...],
        revision: int,
        created_at: datetime,
        updated_at: datetime,
    ) -> "StudyPlan":
        cls._validate_authorship(student_id, source, creator_id)
        cls.validate_schedule(wake_at, sleep_at, blocks)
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
        instance.timezone = TEHRAN_TIMEZONE
        instance.wake_at = wake_at
        instance.sleep_at = sleep_at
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
        wake_at: datetime,
        sleep_at: datetime,
        blocks: tuple[PlanBlock, ...],
        at: datetime,
    ) -> None:
        self._assert_creator_and_future(actor_id, at)
        if expected_revision != self.revision:
            raise errors.StudyPlanRevisionConflict()
        self.validate_schedule(wake_at, sleep_at, blocks)
        self.wake_at = wake_at
        self.sleep_at = sleep_at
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
        return datetime.combine(self.plan_date, time.min, TEHRAN).astimezone(UTC)

    def _assert_creator_and_future(
        self, actor_id: types.CreatorId, at: datetime
    ) -> None:
        _validate_utc(at)
        if actor_id != self.creator_id:
            raise errors.StudyPlanModificationNotAllowed(
                "only the creator may modify this plan"
            )
        if at >= self.cutoff_at:
            raise errors.StudyPlanModificationNotAllowed()

    @staticmethod
    def _validate_authorship(
        student_id: types.StudentId, source: PlanSource, creator_id: types.CreatorId
    ) -> None:
        if source is PlanSource.SELF and creator_id != student_id:
            raise errors.InvalidStudyPlan("self plan creator must be the student")
        if source is PlanSource.COUNSELOR and creator_id == student_id:
            raise errors.InvalidStudyPlan(
                "counselor plan creator must differ from student"
            )

    @staticmethod
    def validate_schedule(
        wake_at: datetime, sleep_at: datetime, blocks: tuple[PlanBlock, ...]
    ) -> None:
        _validate_utc(wake_at)
        _validate_utc(sleep_at)
        if wake_at >= sleep_at or not blocks:
            raise errors.InvalidStudyPlan("awake interval requires blocks")
        ordered = tuple(sorted(blocks, key=lambda item: item.starts_at))
        if ordered != blocks:
            raise errors.InvalidStudyPlan("blocks must be ordered by start time")
        if blocks[0].starts_at != wake_at or blocks[-1].ends_at != sleep_at:
            raise errors.InvalidStudyPlan("blocks must cover the awake interval")
        for previous, following in pairwise(blocks):
            if previous.ends_at != following.starts_at:
                raise errors.InvalidStudyPlan("blocks must be contiguous")
