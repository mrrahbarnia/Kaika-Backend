"""Few-shot example narratives organized by diagnostic pattern and sub-scenario."""

from .ebbinghaus_decay import (
    EBBINGHAUS_DECAY_EXAMPLES,
    EbbinghausDecaySubScenario,
)
from .empty_report import EMPTY_REPORT_EXAMPLE
from .speed_deficit import (
    SPEED_DEFICIT_EXAMPLES,
    SpeedDeficitSubScenario,
)

# from .winning_formula import WINNING_FORMULA_EXAMPLE  # Superpowers temporarily disabled

__all__ = [
    "EBBINGHAUS_DECAY_EXAMPLES",
    "EMPTY_REPORT_EXAMPLE",
    "SPEED_DEFICIT_EXAMPLES",
    "EbbinghausDecaySubScenario",
    "SpeedDeficitSubScenario",
    # "WINNING_FORMULA_EXAMPLE",  # Superpowers temporarily disabled
]
