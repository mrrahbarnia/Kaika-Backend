from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .... import domain


class ActivityBlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: time
    end_time: time
    kind: Literal[domain.BlockKind.ACTIVITY]
    activity_type: domain.ActivityType
    note: str | None = None


class StudyBlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: time
    end_time: time
    kind: Literal[domain.BlockKind.STUDY]
    catalog_id: domain.CatalogId
    study_method: domain.StudyMethod
    study_material: domain.StudyMaterial | None = None
    question_type: domain.QuestionType | None = None


type PlanBlockIn = Annotated[
    ActivityBlockIn | StudyBlockIn, Field(discriminator="kind")
]


class CreatePlanIn(BaseModel):
    plan_date: date
    wake_time: time
    sleep_time: time
    blocks: Annotated[list[PlanBlockIn], Field(min_length=1)]


class ReplacePlanIn(BaseModel):
    expected_revision: Annotated[int, Field(gt=0)]
    wake_time: time
    sleep_time: time
    blocks: Annotated[list[PlanBlockIn], Field(min_length=1)]


class ActivityBlockOut(BaseModel):
    block_id: domain.PlanBlockId
    starts_at: datetime
    ends_at: datetime
    start_time: time
    end_time: time
    kind: Literal[domain.BlockKind.ACTIVITY]
    activity_type: domain.ActivityType
    note: str | None


class StudyBlockOut(BaseModel):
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


type PlanBlockOut = Annotated[
    ActivityBlockOut | StudyBlockOut, Field(discriminator="kind")
]


class PlanOut(BaseModel):
    plan_id: domain.PlanId
    student_id: domain.StudentId
    source: domain.PlanSource
    creator_id: domain.CreatorId
    plan_date: date
    timezone: Annotated[
        str, Field(description="IANA timezone used for local clock fields.")
    ]
    wake_at: datetime
    sleep_at: datetime
    wake_time: time
    sleep_time: time
    revision: int
    created_at: datetime
    updated_at: datetime
    blocks: tuple[PlanBlockOut, ...]


class PlanListOut(BaseModel):
    items: tuple[PlanOut, ...]
