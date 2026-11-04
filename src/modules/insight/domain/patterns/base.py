from dataclasses import dataclass
from typing import Protocol

from .. import types
from ..types import AcademicTrack


@dataclass(frozen=True, kw_only=True)
class EvaluationContext:
    snapshot: types.ExamSubjectSnapshot
    habit: types.HabitTelemetrySnapshot | None = None
    habit_summary: types.QuestionBlockTelemetrySummary | None = None
    grade_ordinal: int | None = None
    track_code: AcademicTrack | None = None
    subject_name: str | None = None
    has_pending_foundational_prescription: bool = False
    subject_weekly_minutes: int = 0


@dataclass(frozen=True, kw_only=True)
class EvaluationOutcome:
    signal: types.EvaluatedSignal | None
    is_clean: bool = False


class PatternEvaluator(Protocol):
    @property
    def pattern_type(self) -> types.PatternType: ...

    def evaluate(self, ctx: EvaluationContext) -> EvaluationOutcome: ...
