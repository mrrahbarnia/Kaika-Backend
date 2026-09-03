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


@dataclass(frozen=True, kw_only=True)
class StudyPlanTodoReported(DomainEvent):
    todo_id: types.PlanTodoId
    student_id: types.StudentId
    completed: bool


@dataclass(frozen=True, kw_only=True)
class StudyPlanActivityBlockReported(DomainEvent):
    block_id: types.PlanBlockId
    student_id: types.StudentId
    completed: bool


@dataclass(frozen=True, kw_only=True)
class StudyPlanLearningBlockReported(DomainEvent):
    block_id: types.PlanBlockId
    student_id: types.StudentId
    incomplete_reason: str | None


@dataclass(frozen=True, kw_only=True)
class StudyPlanQuestionResultReported(DomainEvent):
    report_block_id: types.PlanBlockId
    questions_block_id: types.PlanBlockId
    student_id: types.StudentId
    actual_question_count: int
    wrong_question_count: int
    unanswered_question_count: int
    wrong_reason: str | None
    unanswered_reason: str | None
