from dataclasses import dataclass
from datetime import date

from src.shared.const import DomainEvent

from . import types


@dataclass(frozen=True, kw_only=True)
class ExamSectionReasonsPayload:
    section_id: types.SectionId
    wrong_count: int
    unanswered_count: int
    uncertain_correct_count: int
    reasons_count: dict[types.QuestionReason, int]


@dataclass(frozen=True, kw_only=True)
class ExamSubjectScorePayload:
    subject_id: types.SubjectId
    score_percentage: float
    total_questions: int
    correct_count: int
    wrong_count: int
    unanswered_count: int
    reasons_count: dict[types.QuestionReason, int]
    sections: tuple[ExamSectionReasonsPayload, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisCompleted(DomainEvent):
    exam_analysis_id: types.ExamAnalysisId
    student_id: types.UserId
    exam_title: str
    exam_date: date | None = None
    subjects: tuple[ExamSubjectScorePayload, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisReadByCounselor(DomainEvent):
    exam_analysis_id: types.ExamAnalysisId
