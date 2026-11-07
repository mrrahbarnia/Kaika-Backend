from datetime import UTC, date, datetime
from uuid import uuid4

from src.modules.insight import domain

NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
START_DATE = date(2026, 10, 1)
END_DATE = date(2026, 10, 14)


def make_subject_snapshot(
    *,
    catalog_id: domain.CatalogId | None = None,
    total_questions: int = 20,
    correct_count: int = 15,
    wrong_count: int = 4,
    unanswered_count: int = 1,
    accuracy_rate: float = 0.75,
    reasons_count: domain.ReasonsCountDict | None = None,
    exam_analysis_id: domain.ExamAnalysisId | None = None,
    exam_title: str = "Test Exam",
    subject_weight: float = 1.0,
    exam_date: date = START_DATE,
) -> domain.ExamSubjectSnapshot:
    return domain.ExamSubjectSnapshot(
        catalog_id=catalog_id or domain.CatalogId(uuid4()),
        total_questions=total_questions,
        correct_count=correct_count,
        wrong_count=wrong_count,
        unanswered_count=unanswered_count,
        accuracy_rate=accuracy_rate,
        reasons_count=reasons_count if reasons_count is not None else {},
        exam_analysis_id=exam_analysis_id or domain.ExamAnalysisId(uuid4()),
        exam_title=exam_title,
        subject_weight=subject_weight,
        exam_date=exam_date,
    )


def make_habit_snapshot(
    *,
    catalog_id: domain.CatalogId | None = None,
    planned_minutes: int = 120,
    actual_minutes: int = 110,
    study_minutes: int = 60,
    review_minutes: int = 20,
    video_minutes: int = 0,
    timed_question_minutes: int = 10,
    practice_question_minutes: int = 20,
) -> domain.HabitTelemetrySnapshot:
    return domain.HabitTelemetrySnapshot(
        catalog_id=catalog_id or domain.CatalogId(uuid4()),
        planned_minutes=planned_minutes,
        actual_minutes=actual_minutes,
        study_minutes=study_minutes,
        review_minutes=review_minutes,
        video_minutes=video_minutes,
        timed_question_minutes=timed_question_minutes,
        practice_question_minutes=practice_question_minutes,
    )


def make_structured_payload() -> domain.StructuredReportPayload:
    cat_id = domain.CatalogId(uuid4())
    chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON,
        student_value=12.0,
        recommended_value=35.0,
        unit="PERCENT",
        labels=("شما", "پیشنهادی"),
        data_points=(12.0, 35.0),
    )
    evidence_metrics = domain.EvidenceMetrics(
        student_value=12.0,
        recommended_value=35.0,
        mark_impact=5.0,
        stability=domain.PatternStability.PERSISTENT,
        triggered_exams=("آزمون ۱",),
        clean_exams=(),
        diagnostic_facts={
            "unreported_blocks_count": 0,
            "pace_ratio": None,
        },
    )
    evidence = domain.EvidenceCard(
        chart=chart,
        metrics=evidence_metrics,
        historical_comparison="بهبود نسبت به دوره قبل",
    )
    recommendation = domain.RecommendationCard(
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        confidence_level=domain.ConfidenceLevel.CONFIRMED,
        repetition_count=2,
        action_text="اضافه کردن ۱ باکس تست زمان‌دار",
        target_minutes=45,
    )
    section = domain.InsightReportSection(
        section_id="speed_deficit_1",
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        headline="کنترل زمان",
        narrative="توضیحات عملکرد",
        evidence=evidence,
        recommendation=recommendation,
    )
    summary = domain.ReportSummaryPayload(
        total_superpowers=0,
        total_bottlenecks=1,
        has_habit_telemetry=True,
    )
    return domain.StructuredReportPayload(
        general_narrative="علی جان، روند پیشرفت دو هفته اخیر شما قابل تقدیر است.",
        summary=summary,
        sections=(section,),
    )


def make_empty_summary() -> domain.ReportSummaryPayload:
    return domain.ReportSummaryPayload(
        total_superpowers=0,
        total_bottlenecks=0,
        has_habit_telemetry=True,
    )
