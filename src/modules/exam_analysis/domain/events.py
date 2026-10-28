from dataclasses import dataclass
from datetime import date

from src.shared.const import DomainEvent

from . import types


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisCompleted(DomainEvent):
    exam_analysis_id: types.ExamAnalysisId
    student_id: types.UserId
    exam_title: str
    exam_date: date | None = None


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisReadByCounselor(DomainEvent):
    exam_analysis_id: types.ExamAnalysisId
