from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Literal

from .. import domain


@dataclass(frozen=True)
class ActorContext:
    user_id: domain.CreatorId
    is_student: bool
    is_counselor: bool


@dataclass(frozen=True, kw_only=True)
class ActivityBlockInput:
    start_time: time
    end_time: time
    activity_type: domain.ActivityType
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class StudyBlockInput:
    start_time: time
    end_time: time
    catalog_id: domain.CatalogId
    study_method: domain.StudyMethod
    study_material: domain.StudyMaterial | None = None
    question_type: domain.QuestionType | None = None


type BlockInput = ActivityBlockInput | StudyBlockInput


@dataclass(frozen=True, kw_only=True)
class PlanScheduleInput:
    plan_date: date
    wake_time: time
    sleep_time: time
    blocks: tuple[BlockInput, ...]


@dataclass(frozen=True, kw_only=True)
class ReplacePlanCommand:
    expected_revision: int
    wake_time: time
    sleep_time: time
    blocks: tuple[BlockInput, ...]


@dataclass(frozen=True)
class ActivityBlockView:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    start_time: time
    end_time: time
    kind: Literal[domain.BlockKind.ACTIVITY]
    activity_type: domain.ActivityType
    note: str | None


@dataclass(frozen=True)
class StudyBlockView:
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    start_time: time
    end_time: time
    kind: Literal[domain.BlockKind.STUDY]
    catalog_id: domain.CatalogId
    study_method: domain.StudyMethod
    study_material: domain.StudyMaterial | None
    question_type: domain.QuestionType | None


type PlanBlockView = ActivityBlockView | StudyBlockView


@dataclass(frozen=True)
class PlanView:
    plan_id: domain.PlanId
    student_id: domain.StudentId
    source: domain.PlanSource
    creator_id: domain.CreatorId
    plan_date: date
    timezone: str
    wake_at: datetime
    sleep_at: datetime
    wake_time: time
    sleep_time: time
    revision: int
    created_at: datetime
    updated_at: datetime
    blocks: tuple[PlanBlockView, ...]
