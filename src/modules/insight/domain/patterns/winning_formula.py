# Superpowers (Winning Formula) are temporarily disabled/dormant across all layers.
# The code below is preserved for future activation when superpower reporting is enabled.

# from typing import TypedDict, cast
#
# from .. import types
# from .base import EvaluationContext, EvaluationOutcome
#
#
# class WinningFormulaDiagnostics(TypedDict):
#     accuracy_rate: float
#     is_breakthrough: bool
#     is_zero_error_mastery: bool
#
#
# def evaluate_winning_formula(
#     subject: types.ExamCatalogSnapshot,
#     habit: types.HabitTelemetrySnapshot | None,
#     baseline_accuracy: float | None = None,
# ) -> types.EvaluatedSignal | None:
#     is_breakthrough = False
#     is_zero_error_mastery = False
#
#     if baseline_accuracy is not None and subject.accuracy_rate >= (
#         baseline_accuracy + 0.10
#     ):
#         is_breakthrough = True
#
#     if subject.wrong_count == 0 and subject.total_questions >= 5:
#         is_zero_error_mastery = True
#
#     if (
#         not is_breakthrough
#         and not is_zero_error_mastery
#         and subject.accuracy_rate < 0.70
#     ):
#         return None
#
#     student_val = round(subject.accuracy_rate * 100, 1)
#     base_val = (
#         round(baseline_accuracy * 100, 1) if baseline_accuracy is not None else 60.0
#     )
#     mark_impact = round(float(subject.correct_count * subject.subject_weight * 1.5), 2)
#     diag: WinningFormulaDiagnostics = {
#         "accuracy_rate": subject.accuracy_rate,
#         "is_breakthrough": is_breakthrough,
#         "is_zero_error_mastery": is_zero_error_mastery,
#     }
#
#     return types.EvaluatedSignal(
#         category=types.InsightCategory.SUPERPOWER,
#         pattern_type=types.PatternType.WINNING_FORMULA,
#         catalog_id=subject.catalog_id,
#         mark_impact=mark_impact,
#         headline="نقطه قوت و الگوی مطالعاتی موفق",
#         chart=types.ChartPayload(
#             chart_type=types.ChartType.TREND_DELTA,
#             student_value=student_val,
#             recommended_value=base_val,
#             unit="PERCENT",
#             labels=("درصد پاسخگویی شما", "میانگین مبنای قبلی"),
#             data_points=(base_val, student_val),
#         ),
#         prescription_type=None,
#         action_text="تثبیت و استمرار الگوی مطالعاتی فعلی در این درس",
#         target_minutes=0,
#         diagnostic_facts=cast(types.DiagnosticFacts, diag),
#     )
#
#
# class WinningFormulaEvaluator:
#     @property
#     def pattern_type(self) -> types.PatternType:
#         return types.PatternType.WINNING_FORMULA
#
#     def evaluate(self, ctx: EvaluationContext) -> EvaluationOutcome:
#         sig = evaluate_winning_formula(ctx.snapshot, ctx.habit)
#         return EvaluationOutcome(signal=sig, is_clean=sig is None)
#
#     def adapt(
#         self,
#         *,
#         candidate: types.EvaluatedSignal,
#         follow_up: types.ClinicalFollowUpData,
#         subject_name: str | None,
#     ) -> types.AdaptedPrescription:
#         _ = (follow_up, subject_name)
#         return types.AdaptedPrescription(
#             headline=candidate.headline,
#             prescription_type=candidate.prescription_type,
#             target_minutes=candidate.target_minutes,
#             action_text=candidate.action_text,
#             adaptation_reason="CONTINUATION",
#         )

