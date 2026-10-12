from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from src.shared.utils import StrippedStr

from .... import domain

TehranPlanDate = Annotated[
    date,
    Field(description="Gregorian calendar date interpreted in Asia/Tehran."),
]
TehranClock = Annotated[
    time,
    Field(
        description=(
            "Local wall-clock time interpreted in Asia/Tehran on the plan date. "
            "For block end_time only, 00:00 may represent the following midnight."
        )
    ),
]
ResolvedUtcInstant = Annotated[
    datetime,
    Field(
        description=(
            "Timezone-aware UTC instant resolved from the plan's Asia/Tehran date "
            "and local clock inputs."
        )
    ),
]
UtcTimestamp = Annotated[
    datetime,
    Field(description="Timezone-aware UTC timestamp."),
]


class ActivityBlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: TehranClock
    end_time: TehranClock
    kind: Literal[domain.BlockKind.ACTIVITY]
    activity_type: domain.ActivityType
    note: str | None = None


class StudyBlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: TehranClock
    end_time: TehranClock
    kind: Literal[domain.BlockKind.STUDY]
    catalog_id: domain.CatalogId
    material: domain.StudyMaterial
    resource_ids: list[domain.ResourceId] = Field(
        default_factory=list[domain.ResourceId]
    )
    note: str | None = None


class ReviewBlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: TehranClock
    end_time: TehranClock
    kind: Literal[domain.BlockKind.REVIEW]
    catalog_id: domain.CatalogId
    material: domain.StudyMaterial
    resource_ids: list[domain.ResourceId] = Field(
        default_factory=list[domain.ResourceId]
    )
    note: str | None = None


class VideoBlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: TehranClock
    end_time: TehranClock
    kind: Literal[domain.BlockKind.VIDEO]
    catalog_id: domain.CatalogId
    instructor_ids: list[domain.InstructorId] = Field(
        default_factory=list[domain.InstructorId]
    )
    note: str | None = None


class QuestionsBlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: TehranClock
    end_time: TehranClock
    kind: Literal[domain.BlockKind.QUESTIONS]
    catalog_id: domain.CatalogId
    question_type: domain.QuestionType
    question_mode: domain.QuestionMode
    question_origin: domain.QuestionOrigin
    suggested_question_count: Annotated[int | None, Field(gt=0)] = None
    resource_ids: list[domain.ResourceId] = Field(
        default_factory=list[domain.ResourceId]
    )
    note: str | None = None


type PlanBlockIn = Annotated[
    ActivityBlockIn | StudyBlockIn | ReviewBlockIn | VideoBlockIn | QuestionsBlockIn,
    Field(discriminator="kind"),
]


class WakeUpTodoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[domain.TodoKind.WAKE_UP]
    time: TehranClock


class SleepTodoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[domain.TodoKind.SLEEP]
    time: TehranClock


class OtherTodoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[domain.TodoKind.OTHER]
    text: Annotated[StrippedStr, Field(min_length=1)]
    time: TehranClock | None = None


type PlanTodoIn = Annotated[
    WakeUpTodoIn | SleepTodoIn | OtherTodoIn,
    Field(discriminator="kind"),
]


class CreatePlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_date: TehranPlanDate
    todos: list[PlanTodoIn] = Field(default_factory=list[PlanTodoIn])
    blocks: list[PlanBlockIn] = Field(default_factory=list[PlanBlockIn])


class CreateFavoritePlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[StrippedStr, Field(min_length=1, max_length=100)]
    todos: list[PlanTodoIn] = Field(default_factory=list[PlanTodoIn])
    blocks: list[PlanBlockIn] = Field(default_factory=list[PlanBlockIn])


class ReplaceFavoritePlanIn(CreateFavoritePlanIn):
    expected_revision: Annotated[int, Field(gt=0)]


class ReplacePlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: Annotated[int, Field(gt=0)]
    todos: list[PlanTodoIn] = Field(default_factory=list[PlanTodoIn])
    blocks: list[PlanBlockIn] = Field(default_factory=list[PlanBlockIn])


class ActivityBlockOut(BaseModel):
    block_id: domain.PlanBlockId
    starts_at: ResolvedUtcInstant
    ends_at: ResolvedUtcInstant
    kind: Literal[domain.BlockKind.ACTIVITY]
    activity_type: domain.ActivityType
    note: str | None


class StudyBlockOut(BaseModel):
    block_id: domain.PlanBlockId
    starts_at: ResolvedUtcInstant
    ends_at: ResolvedUtcInstant
    kind: Literal[domain.BlockKind.STUDY]
    catalog_id: domain.CatalogId
    material: domain.StudyMaterial
    resource_ids: tuple[domain.ResourceId, ...]
    note: str | None


class ReviewBlockOut(BaseModel):
    block_id: domain.PlanBlockId
    starts_at: ResolvedUtcInstant
    ends_at: ResolvedUtcInstant
    kind: Literal[domain.BlockKind.REVIEW]
    catalog_id: domain.CatalogId
    material: domain.StudyMaterial
    resource_ids: tuple[domain.ResourceId, ...]
    note: str | None


class VideoBlockOut(BaseModel):
    block_id: domain.PlanBlockId
    starts_at: ResolvedUtcInstant
    ends_at: ResolvedUtcInstant
    kind: Literal[domain.BlockKind.VIDEO]
    catalog_id: domain.CatalogId
    instructor_ids: tuple[domain.InstructorId, ...]
    note: str | None


class QuestionsBlockOut(BaseModel):
    block_id: domain.PlanBlockId
    starts_at: ResolvedUtcInstant
    ends_at: ResolvedUtcInstant
    kind: Literal[domain.BlockKind.QUESTIONS]
    catalog_id: domain.CatalogId
    question_type: domain.QuestionType
    question_mode: domain.QuestionMode
    question_origin: domain.QuestionOrigin
    suggested_question_count: int | None
    resource_ids: tuple[domain.ResourceId, ...]
    note: str | None


type PlanBlockOut = Annotated[
    ActivityBlockOut
    | StudyBlockOut
    | ReviewBlockOut
    | VideoBlockOut
    | QuestionsBlockOut,
    Field(discriminator="kind"),
]


class WakeUpTodoOut(BaseModel):
    todo_id: domain.PlanTodoId
    kind: Literal[domain.TodoKind.WAKE_UP]
    scheduled_at: ResolvedUtcInstant


class SleepTodoOut(BaseModel):
    todo_id: domain.PlanTodoId
    kind: Literal[domain.TodoKind.SLEEP]
    scheduled_at: ResolvedUtcInstant


class OtherTodoOut(BaseModel):
    todo_id: domain.PlanTodoId
    kind: Literal[domain.TodoKind.OTHER]
    text: str
    scheduled_at: ResolvedUtcInstant | None


type PlanTodoOut = Annotated[
    WakeUpTodoOut | SleepTodoOut | OtherTodoOut,
    Field(discriminator="kind"),
]


class PlanOut(BaseModel):
    plan_id: domain.PlanId
    student_id: domain.StudentId
    source: domain.PlanSource
    creator_id: domain.CreatorId
    plan_date: TehranPlanDate
    revision: int
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    todos: tuple[PlanTodoOut, ...]
    blocks: tuple[PlanBlockOut, ...]


class FavoriteTodoOut(BaseModel):
    todo_id: domain.FavoritePlanTodoId
    kind: domain.TodoKind
    time: TehranClock | None
    text: str | None


class FavoriteBlockOut(BaseModel):
    block_id: domain.FavoritePlanBlockId
    kind: domain.BlockKind
    start_time: TehranClock
    end_time: TehranClock
    activity_type: domain.ActivityType | None = None
    catalog_id: domain.CatalogId | None = None
    material: domain.StudyMaterial | None = None
    question_type: domain.QuestionType | None = None
    question_mode: domain.QuestionMode | None = None
    question_origin: domain.QuestionOrigin | None = None
    suggested_question_count: int | None = None
    resource_ids: tuple[domain.ResourceId, ...] = ()
    instructor_ids: tuple[domain.InstructorId, ...] = ()
    note: str | None = None


class FavoritePlanOut(BaseModel):
    favorite_plan_id: domain.FavoritePlanId
    owner_id: domain.CreatorId
    name: str
    revision: int
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    todos: tuple[FavoriteTodoOut, ...]
    blocks: tuple[FavoriteBlockOut, ...]


class FavoritePlanSummaryOut(BaseModel):
    favorite_plan_id: domain.FavoritePlanId
    owner_id: domain.CreatorId
    name: str
    revision: int
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class FavoritePlanSummaryListOut(BaseModel):
    items: tuple[FavoritePlanSummaryOut, ...]


class CompletionReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completed: bool
    note: str | None = None


class QuestionResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actual_question_count: Annotated[int, Field(ge=0)]
    wrong_question_count: Annotated[int, Field(ge=0)]
    unanswered_question_count: Annotated[int, Field(ge=0)]
    wrong_reason: domain.QuestionOutcomeReason | None = None
    unanswered_reason: domain.QuestionOutcomeReason | None = None
    wrong_reason_other_note: str | None = None
    unanswered_reason_other_note: str | None = None
    note: str | None = None


class CompletionReportOut(BaseModel):
    completed: bool
    note: str | None
    updated_at: UtcTimestamp


class LearningReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incomplete_reason: domain.LearningIncompleteReason | None = Field(
        default=None,
        validation_alias=AliasChoices("incomplete_reason", "reason"),
    )
    incomplete_reason_other_note: str | None = Field(
        default=None,
        validation_alias=AliasChoices("incomplete_reason_other_note", "other_note"),
    )
    note: str | None = None


class LearningReportOut(BaseModel):
    note: str | None
    incomplete_reason: domain.LearningIncompleteReason | None
    incomplete_reason_other_note: str | None
    updated_at: UtcTimestamp


class QuestionResultOut(BaseModel):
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
    updated_at: UtcTimestamp


class QuestionsReportOut(BaseModel):
    learning: LearningReportOut | None
    question_result: QuestionResultOut | None


class ActivityBlockDetailOut(ActivityBlockOut):
    report: CompletionReportOut | None


class StudyBlockDetailOut(StudyBlockOut):
    report: LearningReportOut | None


class ReviewBlockDetailOut(ReviewBlockOut):
    report: LearningReportOut | None


class VideoBlockDetailOut(VideoBlockOut):
    report: LearningReportOut | None


class QuestionsBlockDetailOut(QuestionsBlockOut):
    report: QuestionsReportOut | None


type PlanBlockDetailOut = Annotated[
    ActivityBlockDetailOut
    | StudyBlockDetailOut
    | ReviewBlockDetailOut
    | VideoBlockDetailOut
    | QuestionsBlockDetailOut,
    Field(discriminator="kind"),
]


class WakeUpTodoDetailOut(WakeUpTodoOut):
    report: CompletionReportOut | None


class SleepTodoDetailOut(SleepTodoOut):
    report: CompletionReportOut | None


class OtherTodoDetailOut(OtherTodoOut):
    report: CompletionReportOut | None


type PlanTodoDetailOut = Annotated[
    WakeUpTodoDetailOut | SleepTodoDetailOut | OtherTodoDetailOut,
    Field(discriminator="kind"),
]


class PlanDetailOut(BaseModel):
    plan_id: domain.PlanId
    student_id: domain.StudentId
    source: domain.PlanSource
    creator_id: domain.CreatorId
    plan_date: TehranPlanDate
    revision: int
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    todos: tuple[PlanTodoDetailOut, ...]
    blocks: tuple[PlanBlockDetailOut, ...]


class ActivityBlockSummaryOut(BaseModel):
    starts_at: ResolvedUtcInstant
    ends_at: ResolvedUtcInstant
    kind: Literal[domain.BlockKind.ACTIVITY]
    activity_type: domain.ActivityType


class LearningBlockSummaryOut(BaseModel):
    starts_at: ResolvedUtcInstant
    ends_at: ResolvedUtcInstant
    kind: Literal[
        domain.BlockKind.STUDY,
        domain.BlockKind.REVIEW,
        domain.BlockKind.VIDEO,
        domain.BlockKind.QUESTIONS,
    ]
    catalog_id: domain.CatalogId


type PlanBlockSummaryOut = Annotated[
    ActivityBlockSummaryOut | LearningBlockSummaryOut,
    Field(discriminator="kind"),
]


class PlanSummaryOut(BaseModel):
    plan_id: domain.PlanId
    plan_date: TehranPlanDate
    source: domain.PlanSource
    blocks: tuple[PlanBlockSummaryOut, ...]


class PlanSummaryListOut(BaseModel):
    items: tuple[PlanSummaryOut, ...]


class StudentFuturePlanStatusQueryIn(BaseModel):
    student_ids: Annotated[
        list[domain.StudentId],
        Field(min_length=1, max_length=100),
    ]

    @field_validator("student_ids")
    @classmethod
    def validate_unique_student_ids(
        cls, student_ids: list[domain.StudentId]
    ) -> list[domain.StudentId]:
        if len(student_ids) != len(set(student_ids)):
            raise ValueError("student_ids must be unique")

        return student_ids


class StudentFuturePlanStatusOut(BaseModel):
    student_id: domain.StudentId
    has_complete_future_plan: bool = Field(
        description=(
            "Whether the requesting counselor authored a counselor plan for every "
            "configured future Tehran calendar date, excluding today."
        )
    )


class StudentFuturePlanStatusQueryOut(BaseModel):
    future_days: Annotated[
        int,
        Field(
            description=(
                "Number of consecutive future Tehran calendar dates evaluated, "
                "excluding today."
            )
        ),
    ]
    items: tuple[StudentFuturePlanStatusOut, ...]
