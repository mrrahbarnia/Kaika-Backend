from dataclasses import dataclass
from datetime import date, datetime
from datetime import time as ClockTime
from typing import Literal, assert_never
from uuid import UUID

from .. import domain


@dataclass(frozen=True)
class ActorContext:
    user_id: domain.CreatorId
    is_student: bool
    is_counselor: bool


@dataclass(frozen=True, kw_only=True)
class ActivityBlockInput:
    start_time: ClockTime
    end_time: ClockTime
    activity_type: domain.ActivityType
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class StudyBlockInput:
    start_time: ClockTime
    end_time: ClockTime
    catalog_id: domain.CatalogId
    material: domain.StudyMaterial
    resource_ids: tuple[domain.ResourceId, ...] = ()
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class ReviewBlockInput:
    start_time: ClockTime
    end_time: ClockTime
    catalog_id: domain.CatalogId
    material: domain.StudyMaterial
    resource_ids: tuple[domain.ResourceId, ...] = ()
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class VideoBlockInput:
    start_time: ClockTime
    end_time: ClockTime
    catalog_id: domain.CatalogId
    instructor_ids: tuple[domain.InstructorId, ...] = ()
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class QuestionsBlockInput:
    start_time: ClockTime
    end_time: ClockTime
    catalog_id: domain.CatalogId
    question_type: domain.QuestionType
    question_mode: domain.QuestionMode
    question_origin: domain.QuestionOrigin
    suggested_question_count: int | None = None
    client_reference_id: UUID | None = None
    resource_ids: tuple[domain.ResourceId, ...] = ()
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class QuestionReportBlockInput:
    start_time: ClockTime
    end_time: ClockTime
    questions_client_reference_id: UUID
    note: str | None = None


type BlockInput = (
    ActivityBlockInput
    | StudyBlockInput
    | ReviewBlockInput
    | VideoBlockInput
    | QuestionsBlockInput
    | QuestionReportBlockInput
)


@dataclass(frozen=True, kw_only=True)
class WakeUpTodoInput:
    time: ClockTime


@dataclass(frozen=True, kw_only=True)
class SleepTodoInput:
    time: ClockTime


@dataclass(frozen=True, kw_only=True)
class OtherTodoInput:
    text: str
    time: ClockTime | None = None


type TodoInput = WakeUpTodoInput | SleepTodoInput | OtherTodoInput


@dataclass(frozen=True, kw_only=True)
class FavoriteScheduleInput:
    name: str
    todos: tuple[TodoInput, ...] = ()
    blocks: tuple[BlockInput, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ReplaceFavoriteCommand:
    expected_revision: int
    name: str
    todos: tuple[TodoInput, ...] = ()
    blocks: tuple[BlockInput, ...] = ()


@dataclass(frozen=True, kw_only=True)
class PlanScheduleInput:
    plan_date: date
    todos: tuple[TodoInput, ...] = ()
    blocks: tuple[BlockInput, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ReplacePlanCommand:
    expected_revision: int
    todos: tuple[TodoInput, ...] = ()
    blocks: tuple[BlockInput, ...] = ()


@dataclass(frozen=True, kw_only=True)
class CompletionReportCommand:
    completed: bool
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class LearningReportCommand:
    note: str | None = None
    incomplete_reason: domain.LearningIncompleteReason | None = None
    incomplete_reason_other_note: str | None = None


@dataclass(frozen=True, kw_only=True)
class QuestionResultCommand:
    actual_question_count: int
    wrong_question_count: int
    unanswered_question_count: int
    wrong_reason: domain.QuestionOutcomeReason | None = None
    unanswered_reason: domain.QuestionOutcomeReason | None = None
    wrong_reason_other_note: str | None = None
    unanswered_reason_other_note: str | None = None
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class CompletionReportView:
    completed: bool
    note: str | None
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class LearningReportView:
    note: str | None
    incomplete_reason: domain.LearningIncompleteReason | None
    incomplete_reason_other_note: str | None
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class QuestionResultView:
    actual_question_count: int
    wrong_question_count: int
    unanswered_question_count: int
    correct_question_count: int
    wrong_reason: domain.QuestionOutcomeReason | None
    unanswered_reason: domain.QuestionOutcomeReason | None
    wrong_reason_other_note: str | None
    unanswered_reason_other_note: str | None
    note: str | None
    completed: Literal[True]
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class PlanReportsView:
    todo_reports: dict[domain.PlanTodoId, CompletionReportView]
    activity_reports: dict[domain.PlanBlockId, CompletionReportView]
    learning_reports: dict[domain.PlanBlockId, LearningReportView]
    question_results: dict[domain.PlanBlockId, QuestionResultView]


@dataclass(frozen=True, kw_only=True)
class PlanDetailView:
    plan: "PlanView"
    reports: PlanReportsView


@dataclass(frozen=True)
class ActivityBlockView:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    kind: Literal[domain.BlockKind.ACTIVITY]
    activity_type: domain.ActivityType
    note: str | None


@dataclass(frozen=True)
class StudyBlockView:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    kind: Literal[domain.BlockKind.STUDY]
    catalog_id: domain.CatalogId
    material: domain.StudyMaterial
    resource_ids: tuple[domain.ResourceId, ...]
    note: str | None


@dataclass(frozen=True)
class ReviewBlockView:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    kind: Literal[domain.BlockKind.REVIEW]
    catalog_id: domain.CatalogId
    material: domain.StudyMaterial
    resource_ids: tuple[domain.ResourceId, ...]
    note: str | None


@dataclass(frozen=True)
class VideoBlockView:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    kind: Literal[domain.BlockKind.VIDEO]
    catalog_id: domain.CatalogId
    instructor_ids: tuple[domain.InstructorId, ...]
    note: str | None


@dataclass(frozen=True)
class QuestionsBlockView:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    kind: Literal[domain.BlockKind.QUESTIONS]
    catalog_id: domain.CatalogId
    question_type: domain.QuestionType
    question_mode: domain.QuestionMode
    question_origin: domain.QuestionOrigin
    suggested_question_count: int | None
    resource_ids: tuple[domain.ResourceId, ...]
    note: str | None


@dataclass(frozen=True)
class QuestionReportBlockView:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    kind: Literal[domain.BlockKind.QUESTION_REPORT]
    questions_block_id: domain.PlanBlockId
    note: str | None


type PlanBlockView = (
    ActivityBlockView
    | StudyBlockView
    | ReviewBlockView
    | VideoBlockView
    | QuestionsBlockView
    | QuestionReportBlockView
)


@dataclass(frozen=True)
class WakeUpTodoView:
    todo_id: domain.PlanTodoId
    kind: Literal[domain.TodoKind.WAKE_UP]
    scheduled_at: datetime


@dataclass(frozen=True)
class SleepTodoView:
    todo_id: domain.PlanTodoId
    kind: Literal[domain.TodoKind.SLEEP]
    scheduled_at: datetime


@dataclass(frozen=True)
class OtherTodoView:
    todo_id: domain.PlanTodoId
    kind: Literal[domain.TodoKind.OTHER]
    text: str
    scheduled_at: datetime | None


type PlanTodoView = WakeUpTodoView | SleepTodoView | OtherTodoView


@dataclass(frozen=True)
class ActivityBlockSummaryView:
    starts_at: datetime
    ends_at: datetime
    kind: Literal[domain.BlockKind.ACTIVITY]
    activity_type: domain.ActivityType


@dataclass(frozen=True)
class QuestionReportBlockSummaryView:
    starts_at: datetime
    ends_at: datetime
    kind: Literal[domain.BlockKind.QUESTION_REPORT]


@dataclass(frozen=True)
class LearningBlockSummaryView:
    starts_at: datetime
    ends_at: datetime
    kind: Literal[
        domain.BlockKind.STUDY,
        domain.BlockKind.REVIEW,
        domain.BlockKind.VIDEO,
        domain.BlockKind.QUESTIONS,
    ]
    catalog_id: domain.CatalogId


type PlanBlockSummaryView = (
    ActivityBlockSummaryView | QuestionReportBlockSummaryView | LearningBlockSummaryView
)


@dataclass(frozen=True)
class PlanSummaryView:
    plan_id: domain.PlanId
    plan_date: date
    source: domain.PlanSource
    blocks: tuple[PlanBlockSummaryView, ...]


@dataclass(frozen=True)
class PlanView:
    plan_id: domain.PlanId
    student_id: domain.StudentId
    source: domain.PlanSource
    creator_id: domain.CreatorId
    plan_date: date
    revision: int
    created_at: datetime
    updated_at: datetime
    todos: tuple[PlanTodoView, ...]
    blocks: tuple[PlanBlockView, ...]


@dataclass(frozen=True, kw_only=True)
class FavoriteTodoView:
    todo_id: domain.FavoritePlanTodoId
    kind: domain.TodoKind
    time: ClockTime | None
    text: str | None


@dataclass(frozen=True, kw_only=True)
class FavoriteBlockView:
    block_id: domain.FavoritePlanBlockId
    kind: domain.BlockKind
    start_time: ClockTime
    end_time: ClockTime
    activity_type: domain.ActivityType | None
    catalog_id: domain.CatalogId | None
    material: domain.StudyMaterial | None
    question_type: domain.QuestionType | None
    question_mode: domain.QuestionMode | None
    question_origin: domain.QuestionOrigin | None
    suggested_question_count: int | None
    resource_ids: tuple[domain.ResourceId, ...]
    instructor_ids: tuple[domain.InstructorId, ...]
    questions_block_id: domain.FavoritePlanBlockId | None
    note: str | None


@dataclass(frozen=True, kw_only=True)
class FavoritePlanView:
    favorite_plan_id: domain.FavoritePlanId
    owner_id: domain.CreatorId
    name: str
    revision: int
    created_at: datetime
    updated_at: datetime
    todos: tuple[FavoriteTodoView, ...]
    blocks: tuple[FavoriteBlockView, ...]


@dataclass(frozen=True, kw_only=True)
class FavoritePlanSummaryView:
    favorite_plan_id: domain.FavoritePlanId
    owner_id: domain.CreatorId
    name: str
    revision: int
    created_at: datetime
    updated_at: datetime


def to_plan_view(plan: domain.StudyPlan) -> PlanView:
    return PlanView(
        plan_id=plan.plan_id,
        student_id=plan.student_id,
        source=plan.source,
        creator_id=plan.creator_id,
        plan_date=plan.plan_date,
        revision=plan.revision,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
        todos=tuple(_todo_view(todo) for todo in plan.todos),
        blocks=tuple(_block_view(block) for block in plan.blocks),
    )


def _todo_view(todo: domain.PlanTodo) -> PlanTodoView:
    match todo:
        case domain.WakeUpTodo() as wake_up:
            return WakeUpTodoView(
                todo_id=wake_up.todo_id,
                kind=domain.TodoKind.WAKE_UP,
                scheduled_at=wake_up.scheduled_at,
            )
        case domain.SleepTodo() as sleep:
            return SleepTodoView(
                todo_id=sleep.todo_id,
                kind=domain.TodoKind.SLEEP,
                scheduled_at=sleep.scheduled_at,
            )
        case domain.OtherTodo() as other:
            return OtherTodoView(
                todo_id=other.todo_id,
                kind=domain.TodoKind.OTHER,
                text=other.text,
                scheduled_at=other.scheduled_at,
            )
        case _:
            assert_never(todo)


def _block_view(block: domain.PlanBlock) -> PlanBlockView:
    match block:
        case domain.ActivityBlock() as activity:
            return ActivityBlockView(
                block_id=activity.block_id,
                starts_at=activity.starts_at,
                ends_at=activity.ends_at,
                kind=domain.BlockKind.ACTIVITY,
                activity_type=activity.activity_type,
                note=activity.note,
            )
        case domain.StudyBlock() as study:
            return StudyBlockView(
                block_id=study.block_id,
                starts_at=study.starts_at,
                ends_at=study.ends_at,
                kind=domain.BlockKind.STUDY,
                catalog_id=study.catalog_id,
                material=study.material,
                resource_ids=study.resource_ids,
                note=study.note,
            )
        case domain.ReviewBlock() as review:
            return ReviewBlockView(
                block_id=review.block_id,
                starts_at=review.starts_at,
                ends_at=review.ends_at,
                kind=domain.BlockKind.REVIEW,
                catalog_id=review.catalog_id,
                material=review.material,
                resource_ids=review.resource_ids,
                note=review.note,
            )
        case domain.VideoBlock() as video:
            return VideoBlockView(
                block_id=video.block_id,
                starts_at=video.starts_at,
                ends_at=video.ends_at,
                kind=domain.BlockKind.VIDEO,
                catalog_id=video.catalog_id,
                instructor_ids=video.instructor_ids,
                note=video.note,
            )
        case domain.QuestionsBlock() as questions:
            return QuestionsBlockView(
                block_id=questions.block_id,
                starts_at=questions.starts_at,
                ends_at=questions.ends_at,
                kind=domain.BlockKind.QUESTIONS,
                catalog_id=questions.catalog_id,
                question_type=questions.question_type,
                question_mode=questions.question_mode,
                question_origin=questions.question_origin,
                suggested_question_count=questions.suggested_question_count,
                resource_ids=questions.resource_ids,
                note=questions.note,
            )
        case domain.QuestionReportBlock() as question_report:
            return QuestionReportBlockView(
                block_id=question_report.block_id,
                starts_at=question_report.starts_at,
                ends_at=question_report.ends_at,
                kind=domain.BlockKind.QUESTION_REPORT,
                questions_block_id=question_report.questions_block_id,
                note=question_report.note,
            )
        case _:
            assert_never(block)
