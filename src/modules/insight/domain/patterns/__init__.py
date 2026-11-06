from .base import EvaluationContext, EvaluationOutcome, PatternEvaluator
from .ebbinghaus_decay import (
    EbbinghausDecayDiagnostics,
    EbbinghausDecayEvaluator,
    evaluate_ebbinghaus_decay,
)
from .speed_deficit import (
    SpeedDeficitDiagnostics,
    SpeedDeficitEvaluator,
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
    "WinningFormulaDiagnostics",
    "WinningFormulaEvaluator",
    "evaluate_ebbinghaus_decay",
    "evaluate_speed_deficit",
    "evaluate_winning_formula",
    "format_prescription_target_text",
    "get_standard_pace_seconds",
]
