"""LLM prompts, counselor guidelines, and pattern few-shot examples for narrative synthesis."""

from .examples import (
    EBBINGHAUS_DECAY_EXAMPLE,
    EMPTY_REPORT_EXAMPLE,
    PATTERN_EXAMPLES,
    SPEED_DEFICIT_EXAMPLE,
    # WINNING_FORMULA_EXAMPLE,  # Superpowers temporarily disabled
)
from .system import SYSTEM_PROMPT

__all__ = [
    "EBBINGHAUS_DECAY_EXAMPLE",
    "EMPTY_REPORT_EXAMPLE",
    "PATTERN_EXAMPLES",
    "SPEED_DEFICIT_EXAMPLE",
    "SYSTEM_PROMPT",
    # "WINNING_FORMULA_EXAMPLE",  # Superpowers temporarily disabled
]
