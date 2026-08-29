from dataclasses import dataclass
from datetime import date

from src.shared.const import DomainEvent

from . import types


@dataclass(frozen=True, kw_only=True)
class StudyPlanCreated(DomainEvent):
    plan_id: types.PlanId
    student_id: types.StudentId
    creator_id: types.CreatorId
    plan_date: date


@dataclass(frozen=True, kw_only=True)
class StudyPlanRevised(DomainEvent):
    plan_id: types.PlanId
    student_id: types.StudentId
    creator_id: types.CreatorId
    revision: int


@dataclass(frozen=True, kw_only=True)
class StudyPlanDeleted(DomainEvent):
    plan_id: types.PlanId
    student_id: types.StudentId
    creator_id: types.CreatorId
