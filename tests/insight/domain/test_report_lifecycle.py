"""Tests for InsightReport aggregate root, counselor review, SLA auto-release, and nudges."""

from uuid import uuid4

import pytest

from src.modules.insight import domain

from .support import (
    END_DATE,
    NOW,
    START_DATE,
    make_empty_summary,
    make_structured_payload,
)


def test_create_report_validates_invariants() -> None:
    student_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    with pytest.raises(domain.InvalidPeriodWindowError):
        domain.InsightReport.create(
            id=report_id,
            student_id=student_id,
            period_start_date=END_DATE,
            period_end_date=START_DATE,
            exam_analysis_ids=(exam_id,),
            has_habit_telemetry=True,
            at=NOW,
        )

    with pytest.raises(domain.EmptyExamAnalysisListError):
        domain.InsightReport.create(
            id=report_id,
            student_id=student_id,
            period_start_date=START_DATE,
            period_end_date=END_DATE,
            exam_analysis_ids=(),
            has_habit_telemetry=True,
            at=NOW,
        )


def test_report_lifecycle_attach_narrative_with_counselor() -> None:
    student_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport.create(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        has_habit_telemetry=True,
        at=NOW,
    )
    payload = make_structured_payload()
    report.attach_narrative(payload=payload, has_assigned_counselor=True, at=NOW)

    assert report.status is domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW
    assert report.general_narrative == payload.general_narrative
    assert report.summary == payload.summary
    assert report.sections == payload.sections

    events = report.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.InsightReportAwaitingCounselor)
    assert events[0].report_id == report_id


def test_report_lifecycle_attach_narrative_unassigned_student() -> None:
    student_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport.create(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        has_habit_telemetry=True,
        at=NOW,
    )

    payload = make_structured_payload()
    report.attach_narrative(payload=payload, has_assigned_counselor=False, at=NOW)

    assert report.status is domain.InsightReportStatus.PUBLISHED
    assert report.published_at == NOW

    events = report.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.InsightReportPublished)
    assert events[0].is_auto_released is False


def test_report_counselor_approve() -> None:
    student_id = domain.UserId(uuid4())
    counselor_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        status=domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
        general_narrative="Text",
        summary=make_empty_summary(),
        sections=(),
        has_habit_telemetry=True,
        created_at=NOW,
        updated_at=NOW,
    )

    report.approve(counselor_id=counselor_id, at=NOW)

    assert report.status is domain.InsightReportStatus.PUBLISHED
    assert report.reviewed_by_user_id == counselor_id
    assert report.published_at == NOW

    events = report.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.InsightReportPublished)
    assert events[0].is_auto_released is False


def test_report_counselor_reject() -> None:
    student_id = domain.UserId(uuid4())
    counselor_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        status=domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
        general_narrative="Text",
        summary=make_empty_summary(),
        sections=(),
        has_habit_telemetry=True,
        created_at=NOW,
        updated_at=NOW,
    )

    report.reject(counselor_id=counselor_id, at=NOW)

    assert report.status is domain.InsightReportStatus.REJECTED
    assert report.reviewed_by_user_id == counselor_id
    assert report.published_at is None
    assert len(report.collect_events()) == 0


def test_report_auto_release_sla() -> None:
    student_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        status=domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
        general_narrative="Text",
        summary=make_empty_summary(),
        sections=(),
        has_habit_telemetry=True,
        created_at=NOW,
        updated_at=NOW,
    )

    report.auto_release_sla(at=NOW)

    assert report.status is domain.InsightReportStatus.EXPIRED_AUTO_PUBLISHED
    assert report.published_at == NOW

    events = report.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.InsightReportPublished)
    assert events[0].is_auto_released is True


def test_report_immutability_guards() -> None:
    student_id = domain.UserId(uuid4())
    counselor_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        status=domain.InsightReportStatus.PUBLISHED,
        general_narrative="Text",
        summary=make_empty_summary(),
        sections=(),
        has_habit_telemetry=True,
        created_at=NOW,
        updated_at=NOW,
        published_at=NOW,
    )

    with pytest.raises(domain.ReportImmutableError):
        report.approve(counselor_id=counselor_id, at=NOW)

    with pytest.raises(domain.ReportImmutableError):
        report.reject(counselor_id=counselor_id, at=NOW)

    with pytest.raises(domain.ReportImmutableError):
        report.auto_release_sla(at=NOW)


def test_record_exam_analysis_nudge() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)

    ledger.record_exam_analysis_nudge(
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        study_minutes=450,
        at=NOW,
    )

    events = ledger.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.StudentExamAnalysisNudgeRequested)
    assert events[0].student_id == student_id
    assert events[0].study_minutes == 450
