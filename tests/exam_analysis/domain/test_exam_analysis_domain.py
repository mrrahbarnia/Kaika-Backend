"""Exam analysis pure domain tests."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from src.modules.exam_analysis import domain

NOW = datetime(2026, 10, 10, 10, 0, tzinfo=UTC)  # 1405-07-18 in Asia/Tehran
YESTERDAY = date(2026, 10, 9)  # 1405-07-17 (17 Mehr 1405)
TOMORROW = date(2026, 10, 11)  # 1405-07-19 (19 Mehr 1405)
DEFAULT_POLICY = domain.NegativeMarkingScoringPolicy()


def _user_id() -> domain.UserId:
    return domain.UserId(uuid4())


def _exam_id() -> domain.ExamAnalysisId:
    return domain.ExamAnalysisId(uuid4())


def _scheduled_exam_id() -> domain.ScheduledExamId:
    return domain.ScheduledExamId(uuid4())


def _scheduled_subject_id() -> domain.ScheduledExamSubjectId:
    return domain.ScheduledExamSubjectId(uuid4())


def _scheduled_section_id() -> domain.ScheduledExamSubjectSectionId:
    return domain.ScheduledExamSubjectSectionId(uuid4())


def _curriculum_id() -> domain.CurriculumId:
    return domain.CurriculumId(uuid4())


def _subject_id() -> domain.SubjectId:
    return domain.SubjectId(uuid4())


def _section_id() -> domain.SectionId:
    return domain.SectionId(uuid4())


def _exam_season_id() -> domain.ExamSeasonId:
    return domain.ExamSeasonId(uuid4())


def _exam_season(
    *,
    exam_season_id: domain.ExamSeasonId | None = None,
    kind: domain.ExamSeasonKind = domain.ExamSeasonKind.ACADEMIC_YEAR,
    jalali_year: int = 1405,
    is_active: bool = True,
    at: datetime = NOW,
) -> domain.ExamSeason:
    return domain.ExamSeason.create(
        id=exam_season_id or _exam_season_id(),
        kind=kind,
        jalali_year=jalali_year,
        is_active=is_active,
        at=at,
    )


def _scheduled_subject(
    *,
    scheduled_exam_id: domain.ScheduledExamId | None = None,
    subject_id: domain.SubjectId | None = None,
    total_questions: int = 10,
    display_order: int = 0,
    section_ids: tuple[domain.SectionId, ...] | None = None,
) -> domain.ScheduledExamSubject:
    sid = _scheduled_subject_id()
    resolved_sections = section_ids if section_ids is not None else (_section_id(),)
    return domain.ScheduledExamSubject(
        id=sid,
        scheduled_exam_id=scheduled_exam_id or _scheduled_exam_id(),
        subject_id=subject_id or _subject_id(),
        total_questions=total_questions,
        display_order=display_order,
        sections=tuple(
            domain.ScheduledExamSubjectSection(
                id=_scheduled_section_id(),
                scheduled_exam_subject_id=sid,
                section_id=sec_id,
            )
            for sec_id in resolved_sections
        ),
    )


def _scheduled_exam(
    *,
    scheduled_exam_id: domain.ScheduledExamId | None = None,
    provider: domain.ExamProvider = domain.ExamProvider.MAZE,
    curriculum_id: domain.CurriculumId | None = None,
    exam_season_id: domain.ExamSeasonId | None = None,
    exam_date: date = YESTERDAY,
    subjects: tuple[domain.ScheduledExamSubject, ...] | None = None,
    at: datetime = NOW,
) -> domain.ScheduledExam:
    eid = scheduled_exam_id or _scheduled_exam_id()
    resolved_subjects = (
        subjects
        if subjects is not None
        else (_scheduled_subject(scheduled_exam_id=eid),)
    )
    return domain.ScheduledExam.create(
        id=eid,
        provider=provider,
        curriculum_id=curriculum_id or _curriculum_id(),
        exam_season_id=exam_season_id or _exam_season_id(),
        exam_date=exam_date,
        subjects=resolved_subjects,
        at=at,
    )


def _incoming_question(
    *,
    question_number: int = 1,
    section_id: domain.SectionId,
    response_status: domain.ResponseStatus = domain.ResponseStatus.WRONG,
    reason: domain.QuestionReason = domain.QuestionReason.SOLVING_OR_CALCULATION_ERROR,
    understanding: domain.SolutionUnderstanding = (
        domain.SolutionUnderstanding.SELF_UNDERSTOOD
    ),
) -> domain.IncomingQuestionAnalysis:
    return domain.IncomingQuestionAnalysis(
        question_number=question_number,
        section_id=section_id,
        response_status=response_status,
        reason=reason,
        solution_understanding=understanding,
    )


# ---------------------------------------------------------------------------
# 1. Jalali Title Derivation
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_gregorian_to_jalali_and_format_exam_title() -> None:
    assert domain.gregorian_to_jalali(date(2026, 3, 21)) == (1405, 1, 1)
    assert domain.gregorian_to_jalali(date(2026, 10, 9)) == (1405, 7, 17)
    assert domain.gregorian_to_jalali(date(2025, 3, 20)) == (1403, 12, 30)
    assert domain.gregorian_to_jalali(date(2025, 3, 21)) == (1404, 1, 1)

    assert (
        domain.format_exam_title(domain.ExamProvider.MAZE, date(2026, 10, 9))
        == "ماز ۱۷ مهر"
    )
    assert (
        domain.format_exam_title(domain.ExamProvider.GHALAMCHI, date(2026, 10, 11))
        == "قلم‌چی ۱۹ مهر"
    )


@pytest.mark.domain
def test_exam_season_title_validation_date_bounds_and_deletion() -> None:
    academic = _exam_season(
        kind=domain.ExamSeasonKind.ACADEMIC_YEAR,
        jalali_year=1405,
        is_active=True,
    )
    summer = _exam_season(
        kind=domain.ExamSeasonKind.SUMMER,
        jalali_year=1406,
        is_active=False,
    )

    assert academic.title == "سال تحصیلی ۱۴۰۵-۱۴۰۶"
    assert summer.title == "تابستان ۱۴۰۶"

    with pytest.raises(domain.InvalidExamSeason):
        _exam_season(jalali_year=1399)
    with pytest.raises(domain.InvalidExamSeason):
        _exam_season(jalali_year=1501)

    # Academic year 1405 accepts Jalali 1405 and 1406 dates, rejects 1404 and 1407
    academic.assert_contains_date(date(2026, 10, 9))  # 1405-07-17
    academic.assert_contains_date(date(2027, 5, 1))  # 1406-02-11
    with pytest.raises(domain.InvalidExamSeason):
        academic.assert_contains_date(date(2025, 10, 9))  # 1404-07-17
    with pytest.raises(domain.InvalidExamSeason):
        academic.assert_contains_date(date(2028, 5, 1))  # 1407-02-12

    # Summer 1406 accepts Jalali 1406 dates, rejects 1405
    summer.assert_contains_date(date(2027, 8, 1))  # 1406-05-10
    with pytest.raises(domain.InvalidExamSeason):
        summer.assert_contains_date(date(2026, 8, 1))  # 1405-05-10

    # Active season cannot be deleted; inactive season can
    with pytest.raises(domain.ExamSeasonCannotBeDeleted):
        academic.assert_deletable()
    summer.assert_deletable()


# ---------------------------------------------------------------------------
# 2. ScheduledExam Aggregate Invariants & Mutability
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_scheduled_exam_create_sorts_subjects_and_derives_title() -> None:
    eid = _scheduled_exam_id()
    season_id = _exam_season_id()
    sub_b = _scheduled_subject(
        scheduled_exam_id=eid, total_questions=25, display_order=2
    )
    sub_a = _scheduled_subject(
        scheduled_exam_id=eid, total_questions=45, display_order=0
    )
    exam = _scheduled_exam(
        scheduled_exam_id=eid,
        provider=domain.ExamProvider.MAZE,
        exam_season_id=season_id,
        exam_date=date(2026, 10, 9),
        subjects=(sub_b, sub_a),
    )

    assert exam.exam_season_id == season_id
    assert exam.title == "ماز ۱۷ مهر"
    assert [s.display_order for s in exam.subjects] == [0, 2]
    assert exam.get_subject(sub_a.subject_id) == sub_a
    assert exam.get_subject(_subject_id()) is None


@pytest.mark.domain
def test_scheduled_exam_rejects_invalid_definitions() -> None:
    eid = _scheduled_exam_id()
    with pytest.raises(domain.InvalidScheduledExam):
        _scheduled_exam(scheduled_exam_id=eid, subjects=())

    dup_subj_id = _subject_id()
    with pytest.raises(domain.InvalidScheduledExam):
        _scheduled_exam(
            scheduled_exam_id=eid,
            subjects=(
                _scheduled_subject(
                    scheduled_exam_id=eid, subject_id=dup_subj_id, display_order=0
                ),
                _scheduled_subject(
                    scheduled_exam_id=eid, subject_id=dup_subj_id, display_order=1
                ),
            ),
        )

    with pytest.raises(domain.InvalidScheduledExam):
        _scheduled_exam(
            scheduled_exam_id=eid,
            subjects=(
                _scheduled_subject(scheduled_exam_id=eid, display_order=0),
                _scheduled_subject(scheduled_exam_id=eid, display_order=0),
            ),
        )

    with pytest.raises(domain.InvalidScheduledExam):
        _scheduled_subject(scheduled_exam_id=eid, total_questions=0)

    with pytest.raises(domain.InvalidScheduledExam):
        _scheduled_subject(scheduled_exam_id=eid, display_order=-1)

    with pytest.raises(domain.InvalidScheduledExam):
        _scheduled_subject(scheduled_exam_id=eid, section_ids=())

    dup_sec = _section_id()
    with pytest.raises(domain.InvalidScheduledExam):
        _scheduled_subject(scheduled_exam_id=eid, section_ids=(dup_sec, dup_sec))


@pytest.mark.domain
def test_scheduled_exam_mutability_and_availability_rules() -> None:
    today = domain.tehran_today(NOW)

    past_exam = _scheduled_exam(exam_date=today - timedelta(days=1))
    today_exam = _scheduled_exam(exam_date=today)
    future_exam = _scheduled_exam(exam_date=today + timedelta(days=1))

    # Past and today exams are immutable for admins, available only in an active season
    with pytest.raises(domain.ScheduledExamImmutable):
        past_exam.assert_mutable(today=today)
    with pytest.raises(domain.ScheduledExamImmutable):
        today_exam.assert_mutable(today=today)
    past_exam.assert_available_for_student(season_is_active=True, today=today)
    today_exam.assert_available_for_student(season_is_active=True, today=today)

    # Inactive season rejects even past/today exams
    with pytest.raises(domain.ScheduledExamSeasonInactive):
        past_exam.assert_available_for_student(season_is_active=False, today=today)

    # Future exams are mutable for admins, not yet available for students
    future_exam.assert_mutable(today=today)
    with pytest.raises(domain.ScheduledExamNotYetAvailable):
        future_exam.assert_available_for_student(season_is_active=True, today=today)

    # Updating future exam succeeds
    replacement_subject = _scheduled_subject(
        scheduled_exam_id=future_exam.id, total_questions=30, display_order=0
    )
    later_at = NOW + timedelta(hours=2)
    new_season_id = _exam_season_id()
    future_exam.update(
        provider=domain.ExamProvider.GHALAMCHI,
        curriculum_id=_curriculum_id(),
        exam_season_id=new_season_id,
        exam_date=today + timedelta(days=7),
        subjects=(replacement_subject,),
        today=today,
        at=later_at,
    )
    assert future_exam.provider is domain.ExamProvider.GHALAMCHI
    assert future_exam.exam_season_id == new_season_id
    assert future_exam.updated_at == later_at
    assert future_exam.subjects == (replacement_subject,)


# ---------------------------------------------------------------------------
# 3. Draft Creation & Subject/Question Invariants
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_create_draft_from_scheduled_exam() -> None:
    scheduled = _scheduled_exam(provider=domain.ExamProvider.MAZE, exam_date=YESTERDAY)
    student_id = _user_id()
    analysis_id = _exam_id()

    analysis = domain.ExamAnalysis.create_draft(
        id=analysis_id,
        student_id=student_id,
        scheduled_exam=scheduled,
        season_is_active=True,
        at=NOW,
    )

    assert analysis.id == analysis_id
    assert analysis.student_id == student_id
    assert analysis.scheduled_exam_id == scheduled.id
    assert analysis.provider is domain.ExamProvider.MAZE
    assert analysis.exam_date == YESTERDAY
    assert analysis.title == "ماز ۱۷ مهر"
    assert analysis.status is domain.ExamAnalysisStatus.DRAFT
    assert analysis.version == 1
    assert analysis.completed_at is None


@pytest.mark.domain
def test_create_draft_rejects_future_or_inactive_season_scheduled_exam() -> None:
    future_scheduled = _scheduled_exam(exam_date=TOMORROW)
    with pytest.raises(domain.ScheduledExamNotYetAvailable):
        domain.ExamAnalysis.create_draft(
            id=_exam_id(),
            student_id=_user_id(),
            scheduled_exam=future_scheduled,
            season_is_active=True,
            at=NOW,
        )

    past_scheduled = _scheduled_exam(exam_date=YESTERDAY)
    with pytest.raises(domain.ScheduledExamSeasonInactive):
        domain.ExamAnalysis.create_draft(
            id=_exam_id(),
            student_id=_user_id(),
            scheduled_exam=past_scheduled,
            season_is_active=False,
            at=NOW,
        )


@pytest.mark.domain
def test_upsert_subject_derives_total_questions_and_validates_membership() -> None:
    scheduled_id = _scheduled_exam_id()
    sub_a = _scheduled_subject(
        scheduled_exam_id=scheduled_id, total_questions=20, display_order=0
    )
    other_exam_subject = _scheduled_subject(
        scheduled_exam_id=_scheduled_exam_id(), total_questions=20
    )
    scheduled = _scheduled_exam(scheduled_exam_id=scheduled_id, subjects=(sub_a,))

    analysis = domain.ExamAnalysis.create_draft(
        id=_exam_id(),
        student_id=_user_id(),
        scheduled_exam=scheduled,
        season_is_active=True,
        at=NOW,
    )

    with pytest.raises(domain.SubjectNotInScheduledExam):
        analysis.upsert_subject(
            scheduled_subject=other_exam_subject,
            correct=10,
            wrong=5,
            unanswered=5,
            uncertain_correct=1,
            at=NOW,
        )

    # Sum must match fixed total_questions = 20
    with pytest.raises(domain.InvalidSubjectResult):
        analysis.upsert_subject(
            scheduled_subject=sub_a,
            correct=10,
            wrong=5,
            unanswered=4,
            uncertain_correct=1,
            at=NOW,
        )

    result = analysis.upsert_subject(
        scheduled_subject=sub_a,
        correct=12,
        wrong=5,
        unanswered=3,
        uncertain_correct=2,
        at=NOW,
    )
    assert result.total_questions == 20
    assert result.scheduled_exam_subject_id == sub_a.id
    assert result.subject_id == sub_a.subject_id
    assert analysis.version == 2


@pytest.mark.domain
def test_upsert_questions_enforces_allowed_sections_and_limits() -> None:
    scheduled_id = _scheduled_exam_id()
    sec_allowed = _section_id()
    sec_forbidden = _section_id()
    sub_a = _scheduled_subject(
        scheduled_exam_id=scheduled_id,
        total_questions=10,
        display_order=0,
        section_ids=(sec_allowed,),
    )
    scheduled = _scheduled_exam(scheduled_exam_id=scheduled_id, subjects=(sub_a,))
    analysis = domain.ExamAnalysis.create_draft(
        id=_exam_id(),
        student_id=_user_id(),
        scheduled_exam=scheduled,
        season_is_active=True,
        at=NOW,
    )
    analysis.upsert_subject(
        scheduled_subject=sub_a,
        correct=7,
        wrong=2,
        unanswered=1,
        uncertain_correct=1,
        at=NOW,
    )

    # Disallowed section rejected
    with pytest.raises(domain.SectionNotInScheduledExam):
        analysis.upsert_questions(
            subject_id=sub_a.subject_id,
            incoming_questions=[
                _incoming_question(
                    question_number=1,
                    section_id=sec_forbidden,
                    response_status=domain.ResponseStatus.WRONG,
                )
            ],
            allowed_sections=sub_a.section_mapping(),
            at=NOW,
        )

    # Exceeding total_questions rejected
    with pytest.raises(domain.InvalidQuestionAnalysis):
        analysis.upsert_questions(
            subject_id=sub_a.subject_id,
            incoming_questions=[
                _incoming_question(
                    question_number=11,
                    section_id=sec_allowed,
                    response_status=domain.ResponseStatus.WRONG,
                )
            ],
            allowed_sections=sub_a.section_mapping(),
            at=NOW,
        )

    # Exceeding WRONG count rejected
    with pytest.raises(domain.TooManyQuestionAnalysesForResponseState):
        analysis.upsert_questions(
            subject_id=sub_a.subject_id,
            incoming_questions=[
                _incoming_question(question_number=1, section_id=sec_allowed),
                _incoming_question(question_number=2, section_id=sec_allowed),
                _incoming_question(question_number=3, section_id=sec_allowed),
            ],
            allowed_sections=sub_a.section_mapping(),
            at=NOW,
        )

    saved = analysis.upsert_questions(
        subject_id=sub_a.subject_id,
        incoming_questions=[
            _incoming_question(
                question_number=1,
                section_id=sec_allowed,
                response_status=domain.ResponseStatus.WRONG,
            ),
            _incoming_question(
                question_number=2,
                section_id=sec_allowed,
                response_status=domain.ResponseStatus.WRONG,
            ),
        ],
        allowed_sections=sub_a.section_mapping(),
        at=NOW,
    )
    assert len(saved) == 2
    assert saved[0].section_id == sec_allowed
    assert saved[0].scheduled_exam_subject_section_id == sub_a.sections[0].id


# ---------------------------------------------------------------------------
# 4. Completion, Partial Subject Subset, Report & Outbox Event
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_complete_allows_subset_of_subjects_and_emits_section_payloads() -> None:
    scheduled_id = _scheduled_exam_id()
    sec_1 = _section_id()
    sec_2 = _section_id()
    sub_1 = _scheduled_subject(
        scheduled_exam_id=scheduled_id,
        total_questions=10,
        display_order=0,
        section_ids=(sec_1, sec_2),
    )
    sub_2 = _scheduled_subject(
        scheduled_exam_id=scheduled_id,
        total_questions=20,
        display_order=1,
    )
    scheduled = _scheduled_exam(
        scheduled_exam_id=scheduled_id,
        provider=domain.ExamProvider.MAZE,
        exam_date=YESTERDAY,
        subjects=(sub_1, sub_2),
    )
    analysis = domain.ExamAnalysis.create_draft(
        id=_exam_id(),
        student_id=_user_id(),
        scheduled_exam=scheduled,
        season_is_active=True,
        at=NOW,
    )

    # Cannot complete empty draft
    with pytest.raises(domain.ExamAnalysisIncomplete):
        analysis.complete(DEFAULT_POLICY, scheduled_exam=scheduled, at=NOW)

    # Analyze only sub_1 (subset of scheduled exam's 2 subjects)
    analysis.upsert_subject(
        scheduled_subject=sub_1,
        correct=6,
        wrong=2,
        unanswered=2,
        uncertain_correct=1,
        at=NOW,
    )
    analysis.upsert_questions(
        subject_id=sub_1.subject_id,
        incoming_questions=[
            _incoming_question(
                question_number=1,
                section_id=sec_1,
                response_status=domain.ResponseStatus.WRONG,
                reason=domain.QuestionReason.FORGOTTEN,
                understanding=domain.SolutionUnderstanding.STILL_NOT_UNDERSTOOD,
            ),
            _incoming_question(
                question_number=2,
                section_id=sec_1,
                response_status=domain.ResponseStatus.WRONG,
                reason=domain.QuestionReason.FORGOTTEN,
                understanding=domain.SolutionUnderstanding.UNDERSTOOD_WITH_SOLUTION,
            ),
            _incoming_question(
                question_number=3,
                section_id=sec_2,
                response_status=domain.ResponseStatus.UNANSWERED,
                reason=domain.QuestionReason.POOR_TIME_MANAGEMENT,
                understanding=domain.SolutionUnderstanding.SELF_UNDERSTOOD,
            ),
            _incoming_question(
                question_number=4,
                section_id=sec_1,
                response_status=domain.ResponseStatus.UNANSWERED,
                reason=domain.QuestionReason.NOT_STUDIED,
                understanding=domain.SolutionUnderstanding.STILL_NOT_UNDERSTOOD,
            ),
            _incoming_question(
                question_number=5,
                section_id=sec_2,
                response_status=domain.ResponseStatus.CORRECT_UNCERTAIN,
                reason=domain.QuestionReason.HESITATION_BETWEEN_OPTIONS,
                understanding=domain.SolutionUnderstanding.SELF_UNDERSTOOD,
            ),
        ],
        allowed_sections=sub_1.section_mapping(),
        at=NOW,
    )

    report = analysis.complete(DEFAULT_POLICY, scheduled_exam=scheduled, at=NOW)
    assert analysis.status is domain.ExamAnalysisStatus.COMPLETED
    assert analysis.completed_at == NOW
    assert report["provider"] == "maze"
    assert report["title"] == "ماز ۱۷ مهر"
    assert report["summary"]["subject_count"] == 1
    assert report["section_distribution"] == {str(sec_1): 3, str(sec_2): 2}
    assert report["subjects"][0]["most_frequent_section_id"] == str(sec_1)
    assert report["subjects"][0]["percentage"] == float(
        DEFAULT_POLICY.calculate_percentage(total_questions=10, correct=6, wrong=2)
    )

    events = analysis.collect_events()
    assert len(events) == 1
    completed = events[0]
    assert isinstance(completed, domain.ExamAnalysisCompleted)
    assert completed.scheduled_exam_id == scheduled.id
    assert completed.provider is domain.ExamProvider.MAZE
    assert completed.curriculum_id == scheduled.curriculum_id
    assert completed.exam_season_id == scheduled.exam_season_id
    assert completed.exam_title == "ماز ۱۷ مهر"
    assert completed.exam_date == YESTERDAY
    assert len(completed.subjects) == 1
    assert set(completed.subjects[0].tested_section_ids) == {sec_1, sec_2}
    sections_by_id: dict[domain.SectionId, domain.ExamSectionReasonsPayload] = {
        s.section_id: s for s in completed.subjects[0].sections
    }
    assert sections_by_id[sec_1].wrong_count == 2
    assert sections_by_id[sec_1].unanswered_count == 1
    assert sections_by_id[sec_1].solution_understanding_counts == {
        domain.SolutionUnderstanding.STILL_NOT_UNDERSTOOD: 2,
        domain.SolutionUnderstanding.UNDERSTOOD_WITH_SOLUTION: 1,
    }
    assert sections_by_id[sec_2].uncertain_correct_count == 1
    assert sections_by_id[sec_2].solution_understanding_counts == {
        domain.SolutionUnderstanding.SELF_UNDERSTOOD: 2,
    }

    # Completed analysis is immutable
    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.remove_subject(subject_id=sub_1.subject_id, at=NOW)
    with pytest.raises(domain.ExamAnalysisAlreadyCompleted):
        analysis.complete(DEFAULT_POLICY, scheduled_exam=scheduled, at=NOW)


@pytest.mark.domain
def test_mark_read_by_counselor_transitions_once() -> None:
    scheduled = _scheduled_exam()
    sub = scheduled.subjects[0]
    analysis = domain.ExamAnalysis.create_draft(
        id=_exam_id(),
        student_id=_user_id(),
        scheduled_exam=scheduled,
        season_is_active=True,
        at=NOW,
    )
    with pytest.raises(domain.ExamAnalysisCannotBeModified):
        analysis.mark_read_by_counselor(at=NOW)

    analysis.upsert_subject(
        scheduled_subject=sub,
        correct=10,
        wrong=0,
        unanswered=0,
        uncertain_correct=0,
        at=NOW,
    )
    analysis.complete(DEFAULT_POLICY, scheduled_exam=scheduled, at=NOW)
    assert analysis.mark_read_by_counselor(at=NOW) is True
    assert analysis.counselor_read_at == NOW
    assert analysis.mark_read_by_counselor(at=NOW + timedelta(minutes=5)) is False


# ---------------------------------------------------------------------------
# 5. Scoring & Comparison Validation
# ---------------------------------------------------------------------------


@pytest.mark.domain
def test_negative_marking_scoring_policy() -> None:
    pct = DEFAULT_POLICY.calculate_percentage(total_questions=45, correct=31, wrong=6)
    # (31 - 2) / 45 * 100 = 64.444... -> 64.44
    assert pct == Decimal("64.44")


@pytest.mark.domain
def test_exam_comparison_validation() -> None:
    student_id = _user_id()
    sub_1 = _subject_id()
    sub_2 = _subject_id()
    c1 = domain.ExamComparisonCandidate(
        exam_analysis_id=_exam_id(),
        student_id=student_id,
        status=domain.ExamAnalysisStatus.COMPLETED,
        subject_ids=frozenset({sub_1, sub_2}),
    )
    c2 = domain.ExamComparisonCandidate(
        exam_analysis_id=_exam_id(),
        student_id=student_id,
        status=domain.ExamAnalysisStatus.COMPLETED,
        subject_ids=frozenset({sub_1, sub_2}),
    )
    domain.validate_exam_comparison((c1, c2), (sub_1, sub_2))

    with pytest.raises(domain.ExamComparisonRequiresCompletedAnalyses):
        draft_candidate = domain.ExamComparisonCandidate(
            exam_analysis_id=_exam_id(),
            student_id=student_id,
            status=domain.ExamAnalysisStatus.DRAFT,
            subject_ids=frozenset({sub_1, sub_2}),
        )
        domain.validate_exam_comparison((c1, draft_candidate), (sub_1, sub_2))

    with pytest.raises(domain.InvalidExamComparison):
        domain.validate_exam_comparison((c1, c2), (sub_1, _subject_id()))
