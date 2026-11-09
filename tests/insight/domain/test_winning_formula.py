"""Tests for Winning Formula (Superpower Discovery) domain evaluator."""

# Superpowers (Winning Formula) are temporarily disabled/dormant across all layers.
# This test is preserved and commented out until superpower evaluation is re-enabled.

# from src.modules.insight import domain
# from .support import make_habit_snapshot, make_subject_snapshot


# def test_evaluate_winning_formula_breakthrough() -> None:
#     subject = make_subject_snapshot(
#         accuracy_rate=0.85, correct_count=17, subject_weight=1.0
#     )
#     habit = make_habit_snapshot()
#
#     # Baseline was 0.70, current is 0.85 (+15% gain >= 10%)
#     signal = domain.evaluate_winning_formula(subject, habit, baseline_accuracy=0.70)
#     assert signal is not None
#     assert signal.category is domain.InsightCategory.SUPERPOWER
#     assert signal.pattern_type is domain.PatternType.WINNING_FORMULA
#     assert signal.prescription_type is None

