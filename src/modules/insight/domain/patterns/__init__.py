from .base import EvaluationContext, EvaluationOutcome, PatternEvaluator
from .ebbinghaus_decay import (
    EbbinghausDecayDiagnostics,
    EbbinghausDecayEvaluator,
    calculate_prescribed_review_target,
    evaluate_ebbinghaus_decay,
    is_computational_subject,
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
from .winning_formula import (
    WinningFormulaDiagnostics,
    WinningFormulaEvaluator,
    evaluate_winning_formula,
)

ALL_PATTERNS: tuple[PatternEvaluator, ...] = (
    SpeedDeficitEvaluator(),
    EbbinghausDecayEvaluator(),
    WinningFormulaEvaluator(),
)

__all__ = [
    "ALL_PATTERNS",
    "EbbinghausDecayDiagnostics",
    "EbbinghausDecayEvaluator",
    "EvaluationContext",
    "EvaluationOutcome",
    "PatternEvaluator",
    "SpeedDeficitDiagnostics",
    "SpeedDeficitEvaluator",
    "SpeedDeficitTier",
    "WinningFormulaDiagnostics",
    "WinningFormulaEvaluator",
    "calculate_prescribed_review_target",
    "calculate_prescribed_target_minutes",
    "evaluate_ebbinghaus_decay",
    "evaluate_speed_deficit",
    "evaluate_winning_formula",
    "format_prescription_target_text",
    "get_standard_pace_seconds",
    "is_computational_subject",
]
