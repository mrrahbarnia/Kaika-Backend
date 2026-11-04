from typing import TypedDict, cast

from .. import types
from .base import EvaluationContext, EvaluationOutcome


class EbbinghausDecayDiagnostics(TypedDict):
    review_minutes: int
    forgotten_errors: int


def evaluate_ebbinghaus_decay(
    subject: types.ExamSubjectSnapshot,
    habit: types.HabitTelemetrySnapshot | None,
) -> types.EvaluatedSignal | None:
    forgotten_errors = subject.reasons_count.get("FORGOTTEN", 0)
    if forgotten_errors <= 0:
        return None

    review_minutes = habit.review_minutes if habit is not None else 0
    recommended_review_minutes = 60.0

    if review_minutes < 45:
        student_val = float(review_minutes)
        mark_impact = round(float(forgotten_errors * subject.subject_weight), 2)
        diag: EbbinghausDecayDiagnostics = {
            "review_minutes": review_minutes,
            "forgotten_errors": forgotten_errors,
        }

        return types.EvaluatedSignal(
            category=types.InsightCategory.BOTTLENECK,
            pattern_type=types.PatternType.EBBINGHAUS_DECAY,
            catalog_id=subject.catalog_id,
            mark_impact=mark_impact,
            headline="افت تسلط و فراموشی مطالب به دلیل مرور ناکافی",
            chart=types.ChartPayload(
                chart_type=types.ChartType.RATIO_COMPARISON,
                student_value=student_val,
                recommended_value=recommended_review_minutes,
                unit="MINUTES",
                labels=("دقایق مرور شما", "حداقل زمان مرور پیشنهادی"),
                data_points=(student_val, recommended_review_minutes),
            ),
            prescription_type=types.PrescriptionType.INCREASE_REVIEW_DOSAGE,
            action_text="اختصاص یک بازه مرور ۴۸ تا ۷۲ ساعت قبل از آزمون",
            target_block_count=1,
            diagnostic_facts=cast(types.DiagnosticFacts, diag),
        )

    return None


class EbbinghausDecayEvaluator:
    @property
    def pattern_type(self) -> types.PatternType:
        return types.PatternType.EBBINGHAUS_DECAY

    def evaluate(self, ctx: EvaluationContext) -> EvaluationOutcome:
        forgotten = ctx.snapshot.reasons_count.get("FORGOTTEN", 0)
        sig = evaluate_ebbinghaus_decay(ctx.snapshot, ctx.habit)
        return EvaluationOutcome(signal=sig, is_clean=forgotten == 0)
