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


def format_prescription_target_text(target_minutes: int) -> str:
    """Formats prescription dosage text indicating weekly dosage over the 14-day cycle."""
    weekly = target_minutes / 2
    if weekly.is_integer():
        weekly_str = f"{int(weekly)}"
    else:
        weekly_str = f"{int(weekly)} الی {int(weekly) + 1}"

    return f"اختصاص {weekly_str} دقیقه در هر هفته (در مجموع {target_minutes} دقیقه برای دو هفته آینده)"


def format_pre_exam_anchor_target_text(target_minutes: int) -> str:
    """Formats per-exam 48h pre-exam review anchor dosage text."""
    return f"اختصاص {target_minutes} دقیقه در ۴۸ ساعت پیش از هر آزمون"


def is_computational_subject(subject_name: str | None) -> bool:
    """Classifies whether the subject is computational/problem-solving based on keyword matching."""
    if not subject_name:
        return False

    normalized = subject_name.strip().lower()
    return any(kw in normalized for kw in COMPUTATIONAL_KEYWORDS)


@dataclass(frozen=True, kw_only=True)
class EvaluationContext:
    snapshot: types.ExamCatalogSnapshot
    habit: types.HabitTelemetrySnapshot | None = None
    habit_summary: types.QuestionBlockTelemetrySummary | None = None
    grade_ordinal: int | None = None
    track_code: AcademicTrack | None = None
    subject_name: str | None = None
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

    def adapt(
        self,
        *,
        candidate: types.EvaluatedSignal,
        follow_up: types.ClinicalFollowUpData,
        subject_name: str | None,
    ) -> types.AdaptedPrescription: ...


__all__ = [
    "COMPUTATIONAL_KEYWORDS",
    "EvaluationContext",
    "EvaluationOutcome",
    "PatternEvaluator",
    "format_pre_exam_anchor_target_text",
    "format_prescription_target_text",
    "is_computational_subject",
]
