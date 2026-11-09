from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from .. import types
from ..types import AcademicTrack

COMPUTATIONAL_KEYWORDS: tuple[str, ...] = (
    "ریاضی",
    "فیزیک",
    "هندسه",
    "حسابان",
    "گسسته",
    "آمار",
    "جبر",
    "math",
    "physics",
    "geometry",
    "calculus",
)


def is_computational_subject(subject_name: str | None) -> bool:
    """Classifies whether the subject is computational/problem-solving based on keyword matching."""
    if not subject_name:
        return False

    normalized = subject_name.strip().lower()
    return any(kw in normalized for kw in COMPUTATIONAL_KEYWORDS)


@dataclass(frozen=True, kw_only=True)
class EvaluationContext:
    snapshot: types.ExamSubjectSnapshot
    habit: types.HabitTelemetrySnapshot | None = None
    habit_summary: types.QuestionBlockTelemetrySummary | None = None
    grade_ordinal: int | None = None
    track_code: AcademicTrack | None = None
    subject_name: str | None = None
    pending_prescriptions: Sequence[types.PrescriptionType] = ()
    subject_weekly_minutes: int = 0
    weekly_variance_detected: bool = False
    variance_note: str | None = None


@dataclass(frozen=True, kw_only=True)
class EvaluationOutcome:
    signal: types.EvaluatedSignal | None
    is_clean: bool = False


class PatternEvaluator(Protocol):
    @property
    def pattern_type(self) -> types.PatternType: ...

    def evaluate(self, ctx: EvaluationContext) -> EvaluationOutcome: ...


__all__ = [
    "COMPUTATIONAL_KEYWORDS",
    "EvaluationContext",
    "EvaluationOutcome",
    "PatternEvaluator",
    "is_computational_subject",
]

