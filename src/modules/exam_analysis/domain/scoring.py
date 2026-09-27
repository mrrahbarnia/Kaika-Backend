from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol


class ExamScoringPolicy(Protocol):
    def calculate_percentage(
        self,
        *,
        total_questions: int,
        correct: int,
        wrong: int,
        unanswered: int,
    ) -> Decimal: ...


class NegativeMarkingScoringPolicy:
    def __init__(
        self,
        wrong_answer_penalty: Decimal | None = None,
    ) -> None:
        self._wrong_answer_penalty: Decimal = (
            wrong_answer_penalty
            if wrong_answer_penalty is not None
            else Decimal(1) / Decimal(3)
        )

    def calculate_percentage(
        self,
        *,
        total_questions: int,
        correct: int,
        wrong: int,
        unanswered: int,
    ) -> Decimal:
        if total_questions <= 0:
            raise ValueError("total_questions must be positive")

        dec_total = Decimal(total_questions)
        dec_correct = Decimal(correct)
        dec_wrong = Decimal(wrong)

        adjusted_score = dec_correct - (dec_wrong * self._wrong_answer_penalty)
        raw_percentage = (adjusted_score / dec_total) * Decimal(100)
        return raw_percentage.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
