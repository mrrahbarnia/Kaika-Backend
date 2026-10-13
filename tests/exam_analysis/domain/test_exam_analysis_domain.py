"""Exam analysis pure domain tests."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from src.modules.exam_analysis import domain

NOW = datetime(2026, 9, 26, 10, 0, tzinfo=UTC)
YESTERDAY = (NOW - timedelta(days=1)).date()
DEFAULT_POLICY = domain.NegativeMarkingScoringPolicy()


def _user_id() -> domain.UserId:
    return domain.UserId(uuid4())


def _exam_id() -> domain.ExamAnalysisId:
    return domain.ExamAnalysisId(uuid4())


def _subject_id() -> domain.SubjectId:
    return domain.SubjectId(uuid4())


def _topic_id() -> domain.TopicId:
    return domain.TopicId(uuid4())


def _subject_result(
    *,
    exam_analysis_id: domain.ExamAnalysisId | None = None,
    subject_id: domain.SubjectId | None = None,
    total_questions: int = 10,
    correct: int = 7,
    wrong: int = 2,
    unanswered: int = 1,
    uncertain_correct: int = 1,
) -> domain.SubjectResult:
    return domain.SubjectResult(
        id=domain.SubjectResultId(uuid4()),
        exam_analysis_id=exam_analysis_id or _exam_id(),
        subject_id=subject_id or _subject_id(),
        total_questions=total_questions,
        correct=correct,
        wrong=wrong,
        unanswered=unanswered,
        uncertain_correct=uncertain_correct,
        created_at=NOW,
        updated_at=NOW,
    )


def _question_analysis(
    *,
    exam_subject_result_id: domain.SubjectResultId | None = None,
    question_number: int = 1,
    response_status: domain.ResponseStatus = domain.ResponseStatus.WRONG,
    reason: domain.QuestionReason = domain.QuestionReason.SOLVING_OR_CALCULATION_ERROR,
    topic_id: domain.TopicId | None = None,
    understanding: domain.SolutionUnderstanding = domain.SolutionUnderstanding.SELF_UNDERSTOOD,
) -> domain.QuestionAnalysis:
    return domain.QuestionAnalysis(
        id=domain.QuestionAnalysisId(uuid4()),
        exam_subject_result_id=exam_subject_result_id
        or domain.SubjectResultId(uuid4()),
        question_number=question_number,
        topic_id=topic_id or _topic_id(),
        response_status=response_status,
        reason=reason,
        solution_understanding=understanding,
        created_at=NOW,
        updated_at=NOW,
    )


def _analysis(
    *,
    student_id: domain.UserId | None = None,
    title: str = "Midterm Exam 2026",
    exam_date: date = YESTERDAY,
    created_at: datetime = NOW,
) -> domain.ExamAnalysis:
    return domain.ExamAnalysis.create_draft(
        id=_exam_id(),
        student_id=student_id or _user_id(),
        title=title,
        exam_date=exam_date,
        at=created_at,
    )


# ---------------------------------------------------------------------------
# 1. Draft Creation & Aggregate Invariants
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_create_draft_initializes_valid_aggregate() -> None:
    student_id = _user_id()
    exam_id = _exam_id()
    analysis = domain.ExamAnalysis.create_draft(
        id=exam_id,
        student_id=student_id,
        title="  Biology Final Exam  ",
        exam_date=YESTERDAY,
        at=NOW,
    )

    assert analysis.id == exam_id
    assert analysis.student_id == student_id
    assert analysis.title == "Biology Final Exam"
    assert analysis.exam_date == YESTERDAY
    assert analysis.created_at == NOW
    assert analysis.updated_at == NOW
    assert analysis.completed_at is None
    assert analysis.status is domain.ExamAnalysisStatus.DRAFT
    assert analysis.version == 1
    assert analysis.subjects == {}
    assert analysis.events == []


@pytest.mark.domain
@pytest.mark.parametrize("invalid_title", ["", "   ", "\t\n  ", "a" * 256])
def test_create_draft_rejects_invalid_title(invalid_title: str) -> None:
    with pytest.raises(domain.InvalidExamAnalysisTitle):
        _analysis(title=invalid_title)


@pytest.mark.domain
def test_create_draft_rejects_future_exam_date() -> None:
    future_date = (NOW + timedelta(days=2)).date()
    with pytest.raises(domain.InvalidExamDate, match="future"):
        _analysis(exam_date=future_date, created_at=NOW)


# ---------------------------------------------------------------------------
# 2. Period Window Invariants
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_period_window_accepts_exam_below_capacity() -> None:
    window = domain.PeriodWindow(
        id=domain.PeriodWindowId(uuid4()),
        start_date=date(2026, 9, 1),
        end_date=date(2026, 9, 30),
        max_exams=2,
        created_at=NOW,
        updated_at=NOW,
    )

    window.assert_has_capacity(existing_exam_count=1)


@pytest.mark.domain
@pytest.mark.parametrize("existing_exam_count", [2, 3])
def test_period_window_rejects_exam_at_or_above_capacity(
    existing_exam_count: int,
) -> None:
    window = domain.PeriodWindow(
        id=domain.PeriodWindowId(uuid4()),
        start_date=date(2026, 9, 1),
        end_date=date(2026, 9, 30),
        max_exams=2,
        created_at=NOW,
        updated_at=NOW,
    )

    with pytest.raises(
        domain.ExamAnalysisQuotaExceeded,
        match="exam creation limit of 2 for period 2026-09-01 to 2026-09-30",
    ):
        window.assert_has_capacity(existing_exam_count=existing_exam_count)


# ---------------------------------------------------------------------------
# 3. Subject Result Invariants & Scoring
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_negative_marking_scoring_policy() -> None:
    policy = domain.NegativeMarkingScoringPolicy()

    # 7 correct, 2 wrong, 1 unanswered out of 10
    # adjusted = 7 - (2 / 3) = 6.333333333333333...
    # percentage = 63.33%
    score = policy.calculate_percentage(
        total_questions=10, correct=7, wrong=2, unanswered=1
    )
    assert score == Decimal("63.33")

    # 100% correct
    perfect = policy.calculate_percentage(
        total_questions=10, correct=10, wrong=0, unanswered=0
    )
    assert perfect == Decimal("100.00")

    # 100% unanswered
    blank = policy.calculate_percentage(
        total_questions=10, correct=0, wrong=0, unanswered=10
    )
    assert blank == Decimal("0.00")

    # All wrong (negative score clamped to 2 decimals)
    # 3 questions, 0 correct, 3 wrong -> (0 - 3/3)/3 * 100 = -33.33%
    all_wrong = policy.calculate_percentage(
        total_questions=3, correct=0, wrong=3, unanswered=0
    )
    assert all_wrong == Decimal("-33.33")

    # Half correct, half wrong: 3 correct, 3 wrong out of 6 -> (3 - 1)/6 * 100 = 33.33%
    half_wrong = policy.calculate_percentage(
        total_questions=6, correct=3, wrong=3, unanswered=0
    )
    assert half_wrong == Decimal("33.33")


@pytest.mark.domain
def test_negative_marking_scoring_policy_rejects_zero_or_negative_total() -> None:
    policy = domain.NegativeMarkingScoringPolicy()
    with pytest.raises(ValueError, match="positive"):
        policy.calculate_percentage(
            total_questions=0, correct=0, wrong=0, unanswered=0
        )
    with pytest.raises(ValueError, match="positive"):
        policy.calculate_percentage(
            total_questions=-5, correct=0, wrong=0, unanswered=0
        )


@pytest.mark.domain
@pytest.mark.parametrize(
    ("total", "correct", "wrong", "unanswered", "uncertain"),
    [
        (0, 0, 0, 0, 0),  # total_questions <= 0
        (-5, 0, 0, 0, 0),  # negative total
        (10, -1, 10, 1, 0),  # negative correct
        (10, 10, -1, 1, 0),  # negative wrong
        (10, 10, 1, -1, 0),  # negative unanswered
        (10, 5, 2, 3, -1),  # negative uncertain_correct
        (10, 6, 2, 1, 0),  # sum (6+2+1=9) != 10
        (10, 7, 2, 2, 0),  # sum (7+2+2=11) != 10
        (10, 5, 2, 3, 6),  # uncertain_correct (6) > correct (5)
    ],
)
def test_subject_result_rejects_invalid_counts(
    total: int, correct: int, wrong: int, unanswered: int, uncertain: int
) -> None:
    with pytest.raises(domain.InvalidSubjectResult):
        _subject_result(
            total_questions=total,
            correct=correct,
            wrong=wrong,
            unanswered=unanswered,
            uncertain_correct=uncertain,
        )


@pytest.mark.domain
def test_custom_scoring_policy_support() -> None:
    class SimpleNoPenaltyScoring:
        def calculate_percentage(
            self,
            *,
            total_questions: int,
            correct: int,
            wrong: int,
            unanswered: int,
        ) -> Decimal:
            return (Decimal(correct) / Decimal(total_questions) * 100).quantize(
                Decimal("0.01")
            )

    custom_policy = SimpleNoPenaltyScoring()
    score = custom_policy.calculate_percentage(
        total_questions=10,
        correct=7,
        wrong=2,
        unanswered=1,
    )
    assert score == Decimal("70.00")


# ---------------------------------------------------------------------------
# 4. Question Analysis Invariants
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_question_analysis_rejects_non_positive_question_number() -> None:
    with pytest.raises(domain.InvalidQuestionAnalysis, match="greater than zero"):
        _question_analysis(question_number=0)

    with pytest.raises(domain.InvalidQuestionAnalysis, match="greater than zero"):
        _question_analysis(question_number=-1)


@pytest.mark.domain
def test_question_reason_category_mapping() -> None:
    assert (
        domain.QuestionReason.NOT_STUDIED.category is domain.ReasonCategory.KNOWLEDGE
    )
    assert (
        domain.QuestionReason.INCOMPLETE_LEARNING.category
        is domain.ReasonCategory.KNOWLEDGE
    )
    assert (
        domain.QuestionReason.FORGOTTEN.category is domain.ReasonCategory.KNOWLEDGE
    )
    assert (
        domain.QuestionReason.INSUFFICIENT_TEST_MASTERY.category
        is domain.ReasonCategory.KNOWLEDGE
    )
    assert domain.QuestionReason.TIME_SHORTAGE.category is domain.ReasonCategory.SKILL
    assert (
        domain.QuestionReason.POOR_TIME_MANAGEMENT.category
        is domain.ReasonCategory.SKILL
    )
    assert (
        domain.QuestionReason.QUESTION_READING_OR_COMPREHENSION_ERROR.category
        is domain.ReasonCategory.SKILL
    )
    assert (
        domain.QuestionReason.SOLVING_OR_CALCULATION_ERROR.category
        is domain.ReasonCategory.SKILL
    )
    assert (
        domain.QuestionReason.HESITATION_BETWEEN_OPTIONS.category
        is domain.ReasonCategory.SKILL
    )
    assert (
        domain.QuestionReason.STRESS_OR_ANXIETY.category
        is domain.ReasonCategory.PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL
    )
    assert (
        domain.QuestionReason.DISTRACTION_OR_LOW_FOCUS.category
        is domain.ReasonCategory.PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL
    )
    assert (
        domain.QuestionReason.POOR_PHYSICAL_CONDITION.category
        is domain.ReasonCategory.PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL
    )


# ---------------------------------------------------------------------------
# 5. Draft Operations: Upsert Subject & Question Analyses
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_upsert_subject_in_draft_adds_and_updates() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    now_update = NOW + timedelta(minutes=5)

    # Add subject
    created = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=6,
        wrong=3,
        unanswered=1,
        uncertain_correct=2,
        at=now_update,
    )
    assert len(analysis.subjects) == 1
    assert created.subject_id == sub_id
    assert created.total_questions == 10
    assert analysis.updated_at == now_update
    assert analysis.version == 2

    # Update the same subject
    later = now_update + timedelta(minutes=5)
    updated = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=7,
        wrong=2,
        unanswered=1,
        uncertain_correct=1,
        at=later,
    )
    assert len(analysis.subjects) == 1
    assert updated.correct == 7
    assert updated.wrong == 2
    assert analysis.updated_at == later
    assert analysis.version == 3


@pytest.mark.domain
def test_remove_subject_from_draft_removes_its_questions_and_updates_revision() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    subject = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=1,
        correct=0,
        wrong=1,
        unanswered=0,
        uncertain_correct=0,
        at=NOW + timedelta(minutes=1),
    )
    question = _question_analysis(
        exam_subject_result_id=subject.id,
        question_number=1,
    )
    analysis.upsert_questions(
        subject_id=sub_id,
        incoming_questions=[question],
        at=NOW + timedelta(minutes=2),
    )
    removed_at = NOW + timedelta(minutes=3)

    removed = analysis.remove_subject(subject_id=sub_id, at=removed_at)

    assert removed is not None
    assert removed is subject
    assert tuple(removed.questions) == (1,)
    assert removed.questions[1].response_status is domain.ResponseStatus.WRONG
    assert analysis.subjects == {}
    assert analysis.version == 4
    assert analysis.updated_at == removed_at


@pytest.mark.domain
def test_remove_missing_subject_does_not_change_draft() -> None:
    analysis = _analysis()
    original_version = analysis.version
    original_updated_at = analysis.updated_at

    removed = analysis.remove_subject(
        subject_id=_subject_id(),
        at=NOW + timedelta(minutes=1),
    )

    assert removed is None
    assert analysis.version == original_version
    assert analysis.updated_at == original_updated_at


@pytest.mark.domain
def test_upsert_questions_allows_incremental_saving_in_draft() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=6,
        wrong=3,
        unanswered=1,
        uncertain_correct=1,
    )

    # In draft mode, partial analysis (e.g. only 1 out of 3 wrong questions analyzed so far) is allowed!
    q1 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
    )
    saved = analysis.upsert_questions(
        subject_id=sub_id,
        incoming_questions=[q1],
        at=NOW + timedelta(minutes=10),
    )

    assert len(saved) == 1
    assert saved[0].question_number == 1
    assert analysis.status is domain.ExamAnalysisStatus.DRAFT
    assert len(analysis.subjects[sub_id].questions) == 1


@pytest.mark.domain
def test_upsert_questions_rejects_duplicate_question_numbers() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=6,
        wrong=3,
        unanswered=1,
        uncertain_correct=1,
    )

    q1 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=5,
        response_status=domain.ResponseStatus.WRONG,
    )
    q2 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=5,
        response_status=domain.ResponseStatus.WRONG,
    )

    with pytest.raises(
        domain.InvalidQuestionAnalysis, match="Duplicate question number"
    ):
        analysis.upsert_questions(
            subject_id=sub_id,
            incoming_questions=[q1, q2],
        )


@pytest.mark.domain
def test_upsert_questions_for_non_existent_subject_raises_error() -> None:
    analysis = _analysis()
    unknown_sub_id = _subject_id()
    q1 = _question_analysis(question_number=1)

    with pytest.raises(domain.InvalidSubjectResult, match="does not exist"):
        analysis.upsert_questions(
            subject_id=unknown_sub_id,
            incoming_questions=[q1],
        )


@pytest.mark.domain
def test_upsert_questions_rejects_question_number_exceeding_total_questions() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=6,
        wrong=3,
        unanswered=1,
        uncertain_correct=1,
    )

    q_invalid = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=11,  # exceeds total_questions=10
        response_status=domain.ResponseStatus.WRONG,
    )

    with pytest.raises(domain.InvalidQuestionAnalysis, match="exceeds total_questions"):
        analysis.upsert_questions(
            subject_id=sub_id,
            incoming_questions=[q_invalid],
        )


@pytest.mark.domain
def test_upsert_questions_rejects_exceeding_counts_in_draft() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=7,
        wrong=2,
        unanswered=1,
        uncertain_correct=1,
    )

    # Try to add 3 WRONG questions when wrong count is 2
    q1 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
    )
    q2 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=2,
        response_status=domain.ResponseStatus.WRONG,
    )
    q3 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=3,
        response_status=domain.ResponseStatus.WRONG,
    )

    with pytest.raises(
        domain.TooManyQuestionAnalysesForResponseState
    ) as exc_info:
        analysis.upsert_questions(
            subject_id=sub_id,
            incoming_questions=[q1, q2, q3],
        )

    err = exc_info.value
    assert isinstance(err.details, dict)
    assert err.details["subject_id"] == str(sub_id)
    assert err.details["response_status"] == domain.ResponseStatus.WRONG.value
    assert err.details["max_allowed"] == 2
    assert err.details["actual"] == 3


@pytest.mark.domain
def test_updating_subject_result_rejects_if_existing_questions_exceed_new_counts() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=7,
        wrong=2,
        unanswered=1,
        uncertain_correct=1,
    )

    q1 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
    )
    q2 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=2,
        response_status=domain.ResponseStatus.WRONG,
    )
    analysis.upsert_questions(
        subject_id=sub_id,
        incoming_questions=[q1, q2],
    )

    # Now attempt to reduce wrong count to 1 while 2 WRONG questions are already saved
    with pytest.raises(
        domain.TooManyQuestionAnalysesForResponseState
    ) as exc_info:
        analysis.upsert_subject(
            subject_id=sub_id,
            total_questions=10,
            correct=8,
            wrong=1,
            unanswered=1,
            uncertain_correct=1,
        )
    assert isinstance(exc_info.value.details, dict)
    assert exc_info.value.details["max_allowed"] == 1
    assert exc_info.value.details["actual"] == 2


# ---------------------------------------------------------------------------
# 6. Completion Invariants & Event Recording
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_complete_rejects_analysis_without_subjects() -> None:
    analysis = _analysis()
    with pytest.raises(domain.ExamAnalysisIncomplete, match="at least one subject"):
        analysis.complete(DEFAULT_POLICY, at=NOW)


@pytest.mark.domain
def test_complete_rejects_partial_question_analyses_with_structured_details() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    # requires: 2 wrong, 1 unanswered, 1 uncertain_correct
    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=7,
        wrong=2,
        unanswered=1,
        uncertain_correct=1,
    )

    # Only provide 1 wrong question analysis
    q1 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
    )
    analysis.upsert_questions(subject_id=sub_id, incoming_questions=[q1])

    with pytest.raises(domain.ExamAnalysisIncomplete) as exc_info:
        analysis.complete(DEFAULT_POLICY, at=NOW)

    err = exc_info.value
    details = err.details
    assert isinstance(details, list)
    assert len(details) == 3
    # Check that each status has missing count
    missing_by_status = {d["response_status"]: d["missing"] for d in details}
    assert missing_by_status[domain.ResponseStatus.WRONG.value] == 1
    assert missing_by_status[domain.ResponseStatus.UNANSWERED.value] == 1
    assert missing_by_status[domain.ResponseStatus.CORRECT_UNCERTAIN.value] == 1


@pytest.mark.domain
def test_complete_succeeds_when_all_questions_analyzed() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    topic_1 = _topic_id()
    topic_2 = _topic_id()

    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=10,
        correct=7,
        wrong=2,
        unanswered=1,
        uncertain_correct=1,
    )

    q1 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
        reason=domain.QuestionReason.SOLVING_OR_CALCULATION_ERROR,
        topic_id=topic_1,
    )
    q2 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=2,
        response_status=domain.ResponseStatus.WRONG,
        reason=domain.QuestionReason.NOT_STUDIED,
        topic_id=topic_1,
    )
    q3 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=3,
        response_status=domain.ResponseStatus.UNANSWERED,
        reason=domain.QuestionReason.TIME_SHORTAGE,
        topic_id=topic_2,
    )
    q4 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=4,
        response_status=domain.ResponseStatus.CORRECT_UNCERTAIN,
        reason=domain.QuestionReason.HESITATION_BETWEEN_OPTIONS,
        topic_id=topic_2,
    )

    analysis.upsert_questions(
        subject_id=sub_id,
        incoming_questions=[q1, q2, q3, q4],
    )

    completed_time = NOW + timedelta(hours=1)
    analysis.complete(DEFAULT_POLICY, at=completed_time)

    assert analysis.status is domain.ExamAnalysisStatus.COMPLETED
    assert analysis.completed_at == completed_time
    assert analysis.updated_at == completed_time

    # Assert recorded domain events
    events = analysis.collect_events()
    assert len(events) == 1
    completed_event = events[0]
    assert isinstance(completed_event, domain.ExamAnalysisCompleted)
    assert completed_event.exam_analysis_id == analysis.id
    assert completed_event.student_id == analysis.student_id
    # Event list is cleared after collect_events
    assert analysis.events == []


@pytest.mark.domain
def test_complete_rejects_already_completed_analysis() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=5,
        correct=5,
        wrong=0,
        unanswered=0,
        uncertain_correct=0,
    )
    analysis.complete(DEFAULT_POLICY, at=NOW)

    with pytest.raises(domain.ExamAnalysisAlreadyCompleted):
        analysis.complete(DEFAULT_POLICY, at=NOW + timedelta(minutes=5))


@pytest.mark.domain
def test_counselor_read_requires_completed_analysis() -> None:
    analysis = _analysis()

    with pytest.raises(domain.ExamAnalysisCannotBeModified, match="completed"):
        analysis.mark_read_by_counselor(at=NOW)

    assert analysis.counselor_read_at is None
    assert analysis.events == []


@pytest.mark.domain
def test_first_counselor_read_sets_timestamp_and_records_one_event() -> None:
    analysis = _analysis()
    analysis.upsert_subject(
        subject_id=_subject_id(),
        total_questions=1,
        correct=1,
        wrong=0,
        unanswered=0,
        uncertain_correct=0,
    )
    analysis.complete(DEFAULT_POLICY, at=NOW)
    analysis.collect_events()
    original_version = analysis.version
    original_updated_at = analysis.updated_at
    first_read_at = NOW + timedelta(minutes=5)

    assert analysis.mark_read_by_counselor(at=first_read_at)

    assert analysis.counselor_read_at == first_read_at
    assert analysis.version == original_version
    assert analysis.updated_at == original_updated_at
    events = analysis.collect_events()
    assert len(events) == 1
    event = events[0]
    assert isinstance(event, domain.ExamAnalysisReadByCounselor)
    assert event.exam_analysis_id == analysis.id
    assert event.occurred_at == first_read_at

    assert not analysis.mark_read_by_counselor(
        at=first_read_at + timedelta(minutes=5)
    )
    assert analysis.counselor_read_at == first_read_at
    assert analysis.version == original_version
    assert analysis.updated_at == original_updated_at
    assert analysis.events == []


# ---------------------------------------------------------------------------
# 7. Deterministic Report Generation
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_report_generation_deterministic_distribution_and_tie_breaking() -> None:
    analysis = _analysis()
    sub1 = _subject_id()
    sub2 = _subject_id()
    topic_a = _topic_id()
    topic_b = _topic_id()

    subj1 = analysis.upsert_subject(
        subject_id=sub1,
        total_questions=10,
        correct=8,
        wrong=1,
        unanswered=1,
        uncertain_correct=0,
    )
    subj2 = analysis.upsert_subject(
        subject_id=sub2,
        total_questions=10,
        correct=6,
        wrong=2,
        unanswered=2,
        uncertain_correct=1,
    )

    # Sub 1: 1 wrong, 1 unanswered
    q1 = _question_analysis(
        exam_subject_result_id=subj1.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
        reason=domain.QuestionReason.SOLVING_OR_CALCULATION_ERROR,
        topic_id=topic_a,
    )
    q2 = _question_analysis(
        exam_subject_result_id=subj1.id,
        question_number=2,
        response_status=domain.ResponseStatus.UNANSWERED,
        reason=domain.QuestionReason.TIME_SHORTAGE,
        topic_id=topic_b,
    )
    analysis.upsert_questions(subject_id=sub1, incoming_questions=[q1, q2])

    # Sub 2: 2 wrong, 2 unanswered, 1 uncertain_correct
    q3 = _question_analysis(
        exam_subject_result_id=subj2.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
        reason=domain.QuestionReason.SOLVING_OR_CALCULATION_ERROR,
        topic_id=topic_a,
    )
    q4 = _question_analysis(
        exam_subject_result_id=subj2.id,
        question_number=2,
        response_status=domain.ResponseStatus.WRONG,
        reason=domain.QuestionReason.NOT_STUDIED,
        topic_id=topic_a,
    )
    q5 = _question_analysis(
        exam_subject_result_id=subj2.id,
        question_number=3,
        response_status=domain.ResponseStatus.UNANSWERED,
        reason=domain.QuestionReason.TIME_SHORTAGE,
        topic_id=topic_b,
    )
    q6 = _question_analysis(
        exam_subject_result_id=subj2.id,
        question_number=4,
        response_status=domain.ResponseStatus.UNANSWERED,
        reason=domain.QuestionReason.POOR_TIME_MANAGEMENT,
        topic_id=topic_b,
    )
    q7 = _question_analysis(
        exam_subject_result_id=subj2.id,
        question_number=5,
        response_status=domain.ResponseStatus.CORRECT_UNCERTAIN,
        reason=domain.QuestionReason.STRESS_OR_ANXIETY,
        topic_id=topic_a,
    )
    analysis.upsert_questions(
        subject_id=sub2, incoming_questions=[q3, q4, q5, q6, q7]
    )

    report = analysis.complete(DEFAULT_POLICY, at=NOW)

    summary = report["summary"]
    assert summary["total_questions"] == 20
    assert summary["correct"] == 14
    assert summary["wrong"] == 3
    assert summary["unanswered"] == 3
    assert summary["uncertain_correct"] == 1
    assert summary["questions_requiring_analysis"] == 7

    reasons = report["reason_distribution"]
    assert (
        reasons[domain.QuestionReason.SOLVING_OR_CALCULATION_ERROR.value] == 2
    )
    assert reasons[domain.QuestionReason.TIME_SHORTAGE.value] == 2
    assert reasons[domain.QuestionReason.NOT_STUDIED.value] == 1
    assert reasons[domain.QuestionReason.POOR_TIME_MANAGEMENT.value] == 1
    assert reasons[domain.QuestionReason.STRESS_OR_ANXIETY.value] == 1

    # Topic distribution:
    topics = report["topic_distribution"]
    assert topics[str(topic_a)] == 4
    assert topics[str(topic_b)] == 3
    assert report["subjects"][0]["most_frequent_topic_id"] is not None

    # Reason category distribution:
    categories = report["category_distribution"]
    assert (
        categories[domain.ReasonCategory.PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL.value]
        == 1
    )
    assert categories[domain.ReasonCategory.SKILL.value] == 5
    assert categories[domain.ReasonCategory.KNOWLEDGE.value] == 1


# ---------------------------------------------------------------------------
# 8. Post-Completion Immutability
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_draft_mutations_do_not_record_domain_events() -> None:
    analysis = _analysis()
    subject_id = _subject_id()

    analysis.update_header(title="Updated draft", at=NOW + timedelta(minutes=1))
    subject = analysis.upsert_subject(
        subject_id=subject_id,
        total_questions=2,
        correct=1,
        wrong=1,
        unanswered=0,
        uncertain_correct=0,
        at=NOW + timedelta(minutes=2),
    )
    question = _question_analysis(
        exam_subject_result_id=subject.id,
        response_status=domain.ResponseStatus.WRONG,
    )
    analysis.upsert_questions(
        subject_id=subject_id,
        incoming_questions=[question],
        at=NOW + timedelta(minutes=3),
    )

    assert analysis.collect_events() == []


@pytest.mark.domain
@pytest.mark.parametrize(
    "non_draft_status",
    [
        domain.ExamAnalysisStatus.PROCESSING,
        domain.ExamAnalysisStatus.COMPLETED,
        domain.ExamAnalysisStatus.FAILED,
    ],
)
def test_non_draft_analysis_rejects_all_mutations_without_changing_state(
    non_draft_status: domain.ExamAnalysisStatus,
) -> None:
    analysis = _analysis()
    subject_id = _subject_id()
    subject = analysis.upsert_subject(
        subject_id=subject_id,
        total_questions=3,
        correct=1,
        wrong=1,
        unanswered=1,
        uncertain_correct=0,
        at=NOW + timedelta(minutes=1),
    )
    analysis.status = non_draft_status

    original_title = analysis.title
    original_exam_date = analysis.exam_date
    original_version = analysis.version
    original_updated_at = analysis.updated_at
    original_completed_at = analysis.completed_at
    original_subject_values = (
        subject.total_questions,
        subject.correct,
        subject.wrong,
        subject.unanswered,
        subject.uncertain_correct,
        subject.updated_at,
        dict(subject.questions),
    )
    incoming_question = _question_analysis(
        exam_subject_result_id=subject.id,
        response_status=domain.ResponseStatus.WRONG,
    )

    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.update_header(
            title="Forbidden update",
            exam_date=YESTERDAY - timedelta(days=1),
            at=NOW + timedelta(hours=1),
        )
    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.assert_can_delete()
    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.upsert_subject(
            subject_id=subject_id,
            total_questions=3,
            correct=2,
            wrong=1,
            unanswered=0,
            uncertain_correct=0,
            at=NOW + timedelta(hours=1),
        )
    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.upsert_questions(
            subject_id=subject_id,
            incoming_questions=[incoming_question],
            at=NOW + timedelta(hours=1),
        )

    completion_error = (
        domain.ExamAnalysisAlreadyCompleted
        if non_draft_status is domain.ExamAnalysisStatus.COMPLETED
        else domain.ExamAnalysisCannotBeModified
    )
    with pytest.raises(completion_error):
        analysis.complete(DEFAULT_POLICY, at=NOW + timedelta(hours=1))

    assert analysis.status is non_draft_status
    assert analysis.title == original_title
    assert analysis.exam_date == original_exam_date
    assert analysis.version == original_version
    assert analysis.updated_at == original_updated_at
    assert analysis.completed_at == original_completed_at
    assert (
        subject.total_questions,
        subject.correct,
        subject.wrong,
        subject.unanswered,
        subject.uncertain_correct,
        subject.updated_at,
        subject.questions,
    ) == original_subject_values
    assert analysis.collect_events() == []


@pytest.mark.domain
def test_completed_analysis_rejects_subject_mutations() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=5,
        correct=3,
        wrong=2,
        unanswered=0,
        uncertain_correct=0,
    )
    q1 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
    )
    q2 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=2,
        response_status=domain.ResponseStatus.WRONG,
    )
    analysis.upsert_questions(subject_id=sub_id, incoming_questions=[q1, q2])

    analysis.complete(DEFAULT_POLICY, at=NOW)
    analysis.collect_events()

    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.upsert_subject(
            subject_id=sub_id,
            total_questions=5,
            correct=2,
            wrong=3,
            unanswered=0,
            uncertain_correct=0,
        )

    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.upsert_subject(
            subject_id=_subject_id(),
            total_questions=5,
            correct=3,
            wrong=2,
            unanswered=0,
            uncertain_correct=0,
        )

    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.remove_subject(subject_id=sub_id)


@pytest.mark.domain
def test_completed_analysis_rejects_question_mutations() -> None:
    analysis = _analysis()
    sub_id = _subject_id()
    subj = analysis.upsert_subject(
        subject_id=sub_id,
        total_questions=5,
        correct=3,
        wrong=2,
        unanswered=0,
        uncertain_correct=0,
    )
    q1 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
        reason=domain.QuestionReason.SOLVING_OR_CALCULATION_ERROR,
    )
    q2 = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=2,
        response_status=domain.ResponseStatus.WRONG,
        reason=domain.QuestionReason.NOT_STUDIED,
    )
    analysis.upsert_questions(subject_id=sub_id, incoming_questions=[q1, q2])

    analysis.complete(DEFAULT_POLICY, at=NOW)
    analysis.collect_events()
    assert analysis.version == 4

    q1_corrected = _question_analysis(
        exam_subject_result_id=subj.id,
        question_number=1,
        response_status=domain.ResponseStatus.WRONG,
        reason=domain.QuestionReason.FORGOTTEN,
    )
    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.upsert_questions(
            subject_id=sub_id,
            incoming_questions=[q1_corrected],
            at=NOW + timedelta(days=1),
        )

    assert analysis.status is domain.ExamAnalysisStatus.COMPLETED
    assert analysis.version == 4
    assert analysis.collect_events() == []


def _comparison_candidate(
    *,
    student_id: domain.UserId,
    status: domain.ExamAnalysisStatus = domain.ExamAnalysisStatus.COMPLETED,
    subject_ids: frozenset[domain.SubjectId],
) -> domain.ExamComparisonCandidate:
    return domain.ExamComparisonCandidate(
        exam_analysis_id=_exam_id(),
        student_id=student_id,
        status=status,
        subject_ids=subject_ids,
    )


@pytest.mark.domain
@pytest.mark.parametrize("exam_count", [2, 5])
def test_exam_comparison_accepts_exam_count_boundaries(exam_count: int) -> None:
    student_id = _user_id()
    subject_ids = (_subject_id(), _subject_id())
    candidates = tuple(
        _comparison_candidate(
            student_id=student_id,
            subject_ids=frozenset(subject_ids),
        )
        for _ in range(exam_count)
    )

    domain.validate_exam_comparison(candidates, subject_ids)


@pytest.mark.domain
def test_exam_comparison_rejects_six_exams_and_duplicate_exams() -> None:
    student_id = _user_id()
    subject_ids = (_subject_id(), _subject_id())
    candidates = tuple(
        _comparison_candidate(
            student_id=student_id,
            subject_ids=frozenset(subject_ids),
        )
        for _ in range(6)
    )
    with pytest.raises(domain.InvalidExamComparison):
        domain.validate_exam_comparison(candidates, subject_ids)

    duplicate_candidates = (candidates[0], candidates[0])
    with pytest.raises(domain.InvalidExamComparison):
        domain.validate_exam_comparison(duplicate_candidates, subject_ids)


@pytest.mark.domain
def test_exam_comparison_requires_one_student_and_completed_exams() -> None:
    subject_ids = (_subject_id(), _subject_id())
    first = _comparison_candidate(
        student_id=_user_id(),
        subject_ids=frozenset(subject_ids),
    )
    second = _comparison_candidate(
        student_id=_user_id(),
        subject_ids=frozenset(subject_ids),
    )
    with pytest.raises(domain.InvalidExamComparison):
        domain.validate_exam_comparison((first, second), subject_ids)

    draft = _comparison_candidate(
        student_id=first.student_id,
        status=domain.ExamAnalysisStatus.DRAFT,
        subject_ids=frozenset(subject_ids),
    )
    with pytest.raises(domain.ExamComparisonRequiresCompletedAnalyses):
        domain.validate_exam_comparison((first, draft), subject_ids)


@pytest.mark.domain
def test_exam_comparison_requires_two_distinct_common_subjects() -> None:
    student_id = _user_id()
    common_subject = _subject_id()
    first_only_subject = _subject_id()
    second_only_subject = _subject_id()
    first = _comparison_candidate(
        student_id=student_id,
        subject_ids=frozenset((common_subject, first_only_subject)),
    )
    second = _comparison_candidate(
        student_id=student_id,
        subject_ids=frozenset((common_subject, second_only_subject)),
    )

    with pytest.raises(domain.InvalidExamComparison):
        domain.validate_exam_comparison((first, second), (common_subject,))
    with pytest.raises(domain.InvalidExamComparison):
        domain.validate_exam_comparison(
            (first, second),
            (common_subject, common_subject),
        )
    with pytest.raises(domain.InvalidExamComparison):
        domain.validate_exam_comparison(
            (first, second),
            (common_subject, first_only_subject),
        )
