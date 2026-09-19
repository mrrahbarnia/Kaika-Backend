from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum, auto

from src.shared.const import AggregateRoot

from . import errors, events, types
from .plan import TEHRAN


class QuestionOutcomeReason(StrEnum):
    CARELESSNESS = auto()
    CONCEPTUAL_WEAKNESS = auto()
    FORGETFULNESS = auto()
    CALCULATION_PROBLEM = auto()
    TIME_SHORTAGE = auto()
    OPTION_HESITATION = auto()
    OTHER = auto()


class LearningIncompleteReason(StrEnum):
    TIME_SHORTAGE = auto()
    TOPIC_DIFFICULTY = auto()
    DISTRACTION = auto()
    FATIGUE = auto()
    INAPPROPRIATE_PLANNING = auto()
    PERSONAL_PROBLEM = auto()
    OTHER = auto()


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise errors.InvalidStudyPlanReport("report timestamps must be UTC")


def _validate_note(note: str | None, name: str) -> None:
    if (note is not None) and (not note.strip()):
        raise errors.InvalidStudyPlanReport(f"{name} must not be blank")


def _validate_other_note(
    reason: QuestionOutcomeReason | LearningIncompleteReason | None,
    note: str | None,
    name: str,
    *,
    required_when_other: bool = False,
) -> None:
    _validate_note(note, name)
    if (note is not None) and (
        reason not in (QuestionOutcomeReason.OTHER, LearningIncompleteReason.OTHER)
    ):
        raise errors.InvalidStudyPlanReport(f"{name} is allowed only for OTHER")
    if (
        required_when_other
        and (reason in (QuestionOutcomeReason.OTHER, LearningIncompleteReason.OTHER))
        and (note is None)
    ):
        raise errors.InvalidStudyPlanReport(f"{name} is required for OTHER")


def assert_daily_report_window(plan_date: date, at: datetime) -> None:
    _validate_utc(at)
    start = datetime.combine(plan_date, time.min, TEHRAN).astimezone(UTC)
    end = datetime.combine(plan_date + timedelta(days=1), time.min, TEHRAN).astimezone(
        UTC
    )
    if not start <= at < end:
        raise errors.StudyPlanReportWindowClosed()


def assert_block_ended(*, block_ends_at: datetime, at: datetime) -> None:
    _validate_utc(block_ends_at)
    _validate_utc(at)
    if at < block_ends_at:
        raise errors.StudyPlanReportStateConflict(
            "reports can only be submitted after the block ends"
        )


def assert_learning_report_window(plan_date: date, at: datetime) -> None:
    _validate_utc(at)
    start = datetime.combine(plan_date, time.min, TEHRAN).astimezone(UTC)
    end = datetime.combine(plan_date + timedelta(days=2), time.min, TEHRAN).astimezone(
        UTC
    )
    if not start <= at < end:
        raise errors.StudyPlanReportWindowClosed()


def learning_block_is_complete(*, completed_seconds: int, planned_seconds: int) -> bool:
    if (completed_seconds < 0) or (planned_seconds <= 0):
        raise errors.InvalidStudyPlanReport("learning durations are invalid")

    return completed_seconds * 10 >= planned_seconds * 9


def assert_incomplete_reason_allowed(
    *,
    block_ends_at: datetime,
    completed_seconds: int,
    planned_seconds: int,
    at: datetime,
) -> None:
    _validate_utc(block_ends_at)
    _validate_utc(at)
    if at < block_ends_at:
        raise errors.StudyPlanReportStateConflict(
            "an incomplete reason is accepted only after the block ends"
        )
    if learning_block_is_complete(
        completed_seconds=completed_seconds, planned_seconds=planned_seconds
    ):
        raise errors.StudyPlanReportStateConflict(
            "a completed learning block cannot have an incomplete reason"
        )


class TodoReport(AggregateRoot):
    def __init__(
        self,
        *,
        todo_id: types.PlanTodoId,
        student_id: types.StudentId,
        completed: bool,
        note: str | None,
        at: datetime,
    ) -> None:
        super().__init__()
        _validate_note(note, "todo report note")
        _validate_utc(at)
        self.todo_id = todo_id
        self.student_id = student_id
        self.completed = completed
        self.note = note
        self.updated_at = at
        self._record(
            events.StudyPlanTodoReported(
                todo_id=todo_id,
                student_id=student_id,
                completed=completed,
                occurred_at=at,
            )
        )


class ActivityBlockReport(AggregateRoot):
    def __init__(
        self,
        *,
        block_id: types.PlanBlockId,
        student_id: types.StudentId,
        creator_id: types.CreatorId,
        completed: bool,
        note: str | None,
        at: datetime,
    ) -> None:
        super().__init__()
        _validate_note(note, "activity report note")
        _validate_utc(at)
        self.block_id = block_id
        self.student_id = student_id
        self.completed = completed
        self.note = note
        self.updated_at = at
        if creator_id != self.student_id:
            self._record(
                events.StudyPlanActivityBlockReported(
                    block_id=block_id,
                    student_id=student_id,
                    completed=completed,
                    occurred_at=at,
                )
            )


class LearningBlockReport(AggregateRoot):
    def __init__(
        self,
        *,
        block_id: types.PlanBlockId,
        student_id: types.StudentId,
        creator_id: types.CreatorId,
        note: str | None,
        incomplete_reason: LearningIncompleteReason | None,
        incomplete_reason_other_note: str | None,
        at: datetime,
    ) -> None:
        super().__init__()
        _validate_note(note, "learning report note")
        _validate_other_note(
            incomplete_reason,
            incomplete_reason_other_note,
            "incomplete reason Other note",
            required_when_other=True,
        )
        _validate_utc(at)
        self.block_id = block_id
        self.student_id = student_id
        self.note = note
        self.incomplete_reason = incomplete_reason
        self.incomplete_reason_other_note = incomplete_reason_other_note
        self.updated_at = at
        if creator_id != self.student_id:
            self._record(
                events.StudyPlanLearningBlockReported(
                    block_id=self.block_id,
                    student_id=self.student_id,
                    incomplete_reason=self.incomplete_reason,
                    occurred_at=at,
                )
            )


class QuestionResult(AggregateRoot):
    def __init__(
        self,
        *,
        block_id: types.PlanBlockId,
        student_id: types.StudentId,
        creator_id: types.CreatorId,
        actual_question_count: int,
        wrong_question_count: int,
        unanswered_question_count: int,
        wrong_reason: QuestionOutcomeReason | None,
        unanswered_reason: QuestionOutcomeReason | None,
        wrong_reason_other_note: str | None,
        unanswered_reason_other_note: str | None,
        note: str | None,
        at: datetime,
    ) -> None:
        super().__init__()
        if (
            min(actual_question_count, wrong_question_count, unanswered_question_count)
            < 0
        ):
            raise errors.InvalidStudyPlanReport("question counts must be nonnegative")

        if wrong_question_count + unanswered_question_count > actual_question_count:
            raise errors.InvalidStudyPlanReport(
                "wrong and unanswered counts cannot exceed actual count"
            )

        self._validate_reason(wrong_question_count, wrong_reason, "wrong")
        self._validate_reason(
            unanswered_question_count, unanswered_reason, "unanswered"
        )
        _validate_other_note(
            wrong_reason, wrong_reason_other_note, "wrong reason Other note"
        )
        _validate_other_note(
            unanswered_reason,
            unanswered_reason_other_note,
            "unanswered reason Other note",
        )
        _validate_note(note, "question result note")
        _validate_utc(at)
        self.block_id = block_id
        self.student_id = student_id
        self.actual_question_count = actual_question_count
        self.wrong_question_count = wrong_question_count
        self.unanswered_question_count = unanswered_question_count
        self.wrong_reason = wrong_reason
        self.unanswered_reason = unanswered_reason
        self.wrong_reason_other_note = wrong_reason_other_note
        self.unanswered_reason_other_note = unanswered_reason_other_note
        self.note = note
        self.updated_at = at
        if creator_id != student_id:
            self._record(
                events.StudyPlanQuestionResultReported(
                    block_id=block_id,
                    student_id=student_id,
                    actual_question_count=actual_question_count,
                    wrong_question_count=wrong_question_count,
                    unanswered_question_count=unanswered_question_count,
                    wrong_reason=(
                        wrong_reason.value if wrong_reason is not None else None
                    ),
                    unanswered_reason=(
                        unanswered_reason.value
                        if unanswered_reason is not None
                        else None
                    ),
                    occurred_at=at,
                )
            )

    @staticmethod
    def _validate_reason(
        count: int, reason: QuestionOutcomeReason | None, name: str
    ) -> None:
        if (count > 0) != (reason is not None):
            raise errors.InvalidStudyPlanReport(
                f"{name} reason is required exactly when its count is positive"
            )

    @property
    def correct_question_count(self) -> int:
        return (
            self.actual_question_count
            - self.wrong_question_count
            - self.unanswered_question_count
        )
