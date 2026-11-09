from .base import (
    COMPUTATIONAL_KEYWORDS,
    EvaluationContext,
    EvaluationOutcome,
    PatternEvaluator,
    is_computational_subject,
)
from .ebbinghaus_decay import (
    EbbinghausDecayDiagnostics,
    EbbinghausDecayEvaluator,
    calculate_prescribed_review_target,
    evaluate_ebbinghaus_decay,
)
from .speed_deficit import (
    SpeedDeficitDiagnostics,
    SpeedDeficitEvaluator,
    SpeedDeficitTier,
    calculate_prescribed_target_minutes,
    evaluate_speed_deficit,
    format_prescription_target_text,
    get_standard_pace_seconds,
)

# from .winning_formula import (
#     WinningFormulaDiagnostics,
#     WinningFormulaEvaluator,
#     evaluate_winning_formula,
# )

ALL_PATTERNS: tuple[PatternEvaluator, ...] = (
    SpeedDeficitEvaluator(),
    EbbinghausDecayEvaluator(),
    # WinningFormulaEvaluator(),  # Superpowers temporarily disabled
)

__all__ = [
    "ALL_PATTERNS",
    "COMPUTATIONAL_KEYWORDS",
    "EbbinghausDecayDiagnostics",
    "EbbinghausDecayEvaluator",
    "EvaluationContext",
    "EvaluationOutcome",
    "PatternEvaluator",
    "SpeedDeficitDiagnostics",
    "SpeedDeficitEvaluator",
    "SpeedDeficitTier",
    # "WinningFormulaDiagnostics",
    # "WinningFormulaEvaluator",
    "calculate_prescribed_review_target",
    "calculate_prescribed_target_minutes",
    "evaluate_ebbinghaus_decay",
    "evaluate_speed_deficit",
    # "evaluate_winning_formula",
    "format_prescription_target_text",
    "get_standard_pace_seconds",
    "is_computational_subject",
]
