"""LLM prompts, counselor guidelines, and pattern few-shot examples for narrative synthesis."""

from .examples import (
    EBBINGHAUS_DECAY_EXAMPLES,
    EMPTY_REPORT_EXAMPLE,
    SPEED_DEFICIT_EXAMPLES,
    EbbinghausDecaySubScenario,
    SpeedDeficitSubScenario,
    # WINNING_FORMULA_EXAMPLE,  # Superpowers temporarily disabled
)
from .system import SYSTEM_PROMPT

__all__ = [
    "EBBINGHAUS_DECAY_EXAMPLES",
    "EMPTY_REPORT_EXAMPLE",
    "SPEED_DEFICIT_EXAMPLES",
    "SYSTEM_PROMPT",
    "EbbinghausDecaySubScenario",
    "SpeedDeficitSubScenario",
    # "WINNING_FORMULA_EXAMPLE",  # Superpowers temporarily disabled
]
