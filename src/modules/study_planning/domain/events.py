from dataclasses import dataclass
from datetime import date

from src.shared.const import DomainEvent

from . import types


@dataclass(frozen=True, kw_only=True)
class PlannedLearningBlockPayload:
    block_id: types.PlanBlockId
    catalog_id: types.CatalogId
    block_kind: types.BlockKind
    planned_minutes: int
    question_mode: types.QuestionMode | None = None


@dataclass(frozen=True, kw_only=True)
class StudyPlanCreated(DomainEvent):
    plan_id: types.PlanId
    student_id: types.StudentId
    creator_id: types.CreatorId
    plan_date: date
    blocks: tuple[PlannedLearningBlockPayload, ...] = ()


@dataclass(frozen=True, kw_only=True)
class StudyPlanRevised(DomainEvent):
    plan_id: types.PlanId
    student_id: types.StudentId
    creator_id: types.CreatorId
    revision: int
    plan_date: date | None = None
    blocks: tuple[PlannedLearningBlockPayload, ...] = ()


@dataclass(frozen=True, kw_only=True)
class StudyPlanDeleted(DomainEvent):
    plan_id: types.PlanId
    student_id: types.StudentId
    creator_id: types.CreatorId
    plan_date: date | None = None


@dataclass(frozen=True, kw_only=True)
class StudyBlockSessionCompleted(DomainEvent):
    session_id: types.SessionId
    plan_id: types.PlanId
    block_id: types.PlanBlockId
    student_id: types.StudentId
    plan_date: date
    catalog_id: types.CatalogId
    block_kind: types.BlockKind
    duration_minutes: int
    question_mode: types.QuestionMode | None = None


@dataclass(frozen=True, kw_only=True)
class QuestionReportSubmitted(DomainEvent):
    plan_id: types.PlanId
    block_id: types.PlanBlockId
    student_id: types.StudentId
    plan_date: date
    catalog_id: types.CatalogId
    question_mode: types.QuestionMode
    actual_question_count: int
    correct_question_count: int
    wrong_question_count: int
    unanswered_question_count: int
    wrong_reason: types.QuestionOutcomeReason | None = None
    unanswered_reason: types.QuestionOutcomeReason | None = None
    is_revision: bool = False
