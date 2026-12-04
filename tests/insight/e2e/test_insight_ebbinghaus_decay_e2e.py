"""Ebbinghaus Decay (Memory & Review Degradation) end-to-end tests across all clinical tiers and policies."""

import asyncio
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa

from src.modules.insight import domain
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import InsightReportModel

from .support import (
    ContainerEndpoints,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    get_official_curriculum_and_subjects,
    make_empty_report_content,
    make_worker_service,
    seed_biology_subject,
    seed_insight_report,
    seed_student_account_and_profile,
)


@pytest.mark.e2e
def test_ebbinghaus_decay_severe_deficit_claim_lifecycle(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 1: Severe review deficit (Scenario A) and worker claim lifecycle.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.EBBINGHAUS_DECAY` (Category: `InsightCategory.BOTTLENECK`).
    2. Exam Evidence:
       - The student completed two consecutive exams ("آزمون ماز ۵ مهر" and "آزمون قلم‌چی ۱۹ مهر").
       - In both exams, significant errors in Mathematics were classified under `FORGOTTEN`
         (4 in exam 1, 3 in exam 2).
       - Because this condition repeats across multiple exams without clean occurrences,
         the engine classifies it with `PatternStability.PERSISTENT` (clean_exams=()).
    3. Review Telemetry Evidence:
       - The student logged only 15 minutes of review in the week prior to Exam 1, whereas their
         weekly study volume (75 mins/week) requires a baseline standard dosage of 30 minutes.
       - Because prior 7-day review minutes (15 min) < standard review dosage (30 min),
         the engine identifies Clinical Scenario A: Severe Review Deficit.
       - The student suffers from memory degradation because concepts fade before exam day
         due to insufficient review time.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.INCREASE_REVIEW_DOSAGE`.
    2. Target: 60 minutes (`target_minutes = 60`), which allocates 30 minutes weekly over
       the 14-day cycle.
    3. Action Text (Computational Discipline):
       "افزایش واحدهای مطالعاتی مرور و حل مجدد تست‌های علامت‌دار (اختصاص 30 دقیقه در هر هفته (در مجموع 60 دقیقه برای دو هفته آینده))"
    4. Chart: Ratio comparison comparing the student's 15 review minutes against the 30-minute standard dosage.
    5. Clinical Objective:
       - Restore memory consolidation by scheduling structured review blocks before forgetting curves steepen.
       - Focus on re-solving flagged/marked questions to reinforce problem-solving patterns.

    Lifecycle Verification:
    -----------------------
    - Verifies database report status remains `GENERATING` during signal preparation.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="علی",
                    last_name="محمدی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # Week 1: 75 mins study volume (60 min study + 15 min review) on Oct 3
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 3),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=15,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # Week 2: 75 mins study volume (75 min study) on Oct 10 (balanced weeks)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 10),
                    catalog_id=math_catalog_id,
                    study_minutes=75,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                exam_id_1 = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id_1,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون ماز ۵ مهر",
                    exam_date=date(2026, 10, 5),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 10,
                            "wrong_count": 7,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 4},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                exam_id_2 = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id_2,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.GHALAMCHI,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون قلم‌چی ۱۹ مهر",
                    exam_date=date(2026, 10, 12),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 6,
                            "unanswered_count": 2,
                            "reasons_count": {"FORGOTTEN": 3},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id_1, exam_id_2),
                )

            worker_service = make_worker_service(session_maker, repo, now)

            prepared = await worker_service.prepare_report_signals(report_id)

            assert prepared.report.id == report_id
            assert prepared.student_name == "علی"
            assert set(prepared.exam_titles) == {
                "آزمون ماز ۵ مهر",
                "آزمون قلم‌چی ۱۹ مهر",
            }
            assert math_catalog_id in prepared.catalog_names

            ebbinghaus_sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            assert ebbinghaus_sig.category is domain.InsightCategory.BOTTLENECK
            assert (
                ebbinghaus_sig.prescription_type
                is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE
            )
            assert ebbinghaus_sig.stability is domain.PatternStability.PERSISTENT
            assert set(ebbinghaus_sig.triggered_exams) == {
                "آزمون ماز ۵ مهر",
                "آزمون قلم‌چی ۱۹ مهر",
            }
            assert ebbinghaus_sig.clean_exams == ()
            assert ebbinghaus_sig.target_minutes == 60
            assert ebbinghaus_sig.mark_impact == 4.0
            assert (
                ebbinghaus_sig.headline
                == "افت ماندگاری مطالب به دلیل مرور ناکافی پیش از آزمون"
            )
            assert "افزایش واحدهای مطالعاتی مرور" in ebbinghaus_sig.action_text
            assert "حل مجدد تست‌های علامت‌دار" in ebbinghaus_sig.action_text
            assert ebbinghaus_sig.diagnostic_facts.get("prior_7d_review_minutes") == 15
            assert ebbinghaus_sig.diagnostic_facts.get("standard_review_dosage") == 30
            assert (
                ebbinghaus_sig.diagnostic_facts.get("prescribed_target_minutes") == 60
            )
            assert (
                ebbinghaus_sig.diagnostic_facts.get("discipline") == "computational"
            )
            assert "weekly_variance_detected" not in ebbinghaus_sig.diagnostic_facts
            assert "variance_note" not in ebbinghaus_sig.diagnostic_facts

            assert ebbinghaus_sig.chart is not None
            assert ebbinghaus_sig.chart.chart_type is domain.ChartType.RATIO_COMPARISON
            assert ebbinghaus_sig.chart.unit == "MINUTES"
            assert ebbinghaus_sig.chart.student_value == 15.0
            assert ebbinghaus_sig.chart.recommended_value == 30.0

            assert len(prepared.sections) >= 1
            ebbinghaus_section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            assert ebbinghaus_section.category is domain.InsightCategory.BOTTLENECK
            assert (
                ebbinghaus_section.recommendation.prescription_type
                is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE
            )
            assert ebbinghaus_section.recommendation.target_minutes == 60
            assert ebbinghaus_section.evidence.chart is not None
            assert ebbinghaus_section.catalog_id == math_catalog_id

            # Verify DB row is still GENERATING
            async with session_maker.begin() as session:
                raw_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == report_id
                    )
                )
                assert raw_report is not None
                assert raw_report.status is domain.InsightReportStatus.GENERATING
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_ebbinghaus_decay_premature_review_temporal_decay(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 2: Premature review / temporal decay (Scenario B: pre_exam_ratio < 0.25).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.EBBINGHAUS_DECAY` (Category: `InsightCategory.BOTTLENECK`).
    2. Exam Evidence:
       - The student took "آزمون جامع سنجش" on Oct 10 and logged 3 `FORGOTTEN` errors in Mathematics.
    3. Review Telemetry Evidence:
       - In the 7 days prior to the exam (Oct 3 to Oct 10), the student completed 70 minutes of review
         (60 min on Oct 4, and only 10 min on Oct 8).
       - Total prior 7-day review (70 min) exceeds the standard weekly dosage (30 min).
       - However, in the critical 48-hour window directly preceding the exam (Oct 8 to Oct 10),
         only 10 minutes were dedicated to review.
       - Pre-exam review ratio = 10 / 70 = 0.1429 (14.3%), which falls far below the 25% threshold.
       - Clinical Insight: The student reviewed early in the cycle, but because the review was not
         anchored close to the exam, temporal memory decay erased key problem-solving formulas and patterns.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ANCHOR_PRE_EXAM_REVIEW`.
    2. Target: 30 minutes per exam (`target_minutes = 30`, matching `standard_review_dosage = 30`).
    3. Action Text (Computational Discipline):
       "انتقال واحدهای مطالعاتی مرور به ۴۸ ساعت پیش از آزمون و بازخوانی فرمول‌ها (اختصاص 30 دقیقه در ۴۸ ساعت پیش از هر آزمون)"
    4. Headline: "فاصله زمانی زیاد آخرین مرور تا روز آزمون و محو الگوها".
    5. Chart: Ratio comparison in PERCENT comparing student's 14.3% pre-exam review share against the 25.0% threshold.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="سارا",
                    last_name="کریمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 6 days before exam (Oct 4): 60 min review + 60 min study = 120 min total
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 4),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=60,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=2,
                )

                # 2 days before exam (Oct 8, within 48h): 10 min review + 70 min study = 80 min total
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 8),
                    catalog_id=math_catalog_id,
                    study_minutes=70,
                    review_minutes=10,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # Balanced week 2 study on Oct 12: 200 min study volume
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 12),
                    catalog_id=math_catalog_id,
                    study_minutes=200,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=2,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون جامع سنجش",
                    exam_date=date(2026, 10, 10),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 5,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 3},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id
            )

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            assert sig.category is domain.InsightCategory.BOTTLENECK
            assert (
                sig.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
            )
            assert (
                sig.headline == "فاصله زمانی زیاد آخرین مرور تا روز آزمون و محو الگوها"
            )
            assert "انتقال واحدهای مطالعاتی مرور" in sig.action_text
            assert "۴۸ ساعت پیش از آزمون" in sig.action_text
            assert "بازخوانی فرمول‌ها" in sig.action_text

            assert sig.chart is not None
            assert sig.chart.chart_type is domain.ChartType.RATIO_COMPARISON
            assert sig.chart.unit == "PERCENT"
            assert sig.chart.student_value == 14.3
            assert sig.chart.recommended_value == 25.0
            assert sig.chart.labels == (
                "سهم مرور در ۴۸ ساعت قبل از آزمون",
                "حداقل سهم مرور متصل به آزمون",
            )

            assert sig.diagnostic_facts.get("prior_7d_review_minutes") == 70
            assert sig.diagnostic_facts.get("pre_exam_review_minutes") == 10
            assert sig.diagnostic_facts.get("pre_exam_review_ratio") == 0.1429
            assert sig.diagnostic_facts.get("standard_review_dosage") == 30
            assert sig.diagnostic_facts.get("prescribed_target_minutes") == 30
            assert sig.target_minutes == 30
            assert domain.format_pre_exam_anchor_target_text(30) in sig.action_text
            assert sig.diagnostic_facts.get("discipline") == "computational"
            assert sig.diagnostic_facts.get("forgotten_errors") == 3
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_ebbinghaus_decay_passive_review_competence_illusion(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 3: Passive review illusion (Scenario C: review >= dosage, pre_exam_ratio >= 0.25, but forgotten >= 2).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.EBBINGHAUS_DECAY` (Category: `InsightCategory.BOTTLENECK`).
    2. Exam Evidence:
       - The student logged 3 `FORGOTTEN` errors in Mathematics on "آزمون جامع قلم‌چی" (Oct 10).
    3. Review Telemetry Evidence:
       - The student logged 60 minutes of review in the 7 days prior to the exam (Oct 3 to Oct 10).
       - In the 48-hour pre-exam window (Oct 8 to Oct 10), the student logged 30 minutes of review.
       - Pre-exam review ratio = 30 / 60 = 0.50 (50.0%), well above the 25% temporal decay threshold.
       - Total review (60 min) comfortably meets the standard dosage (30 min).
       - Clinical Insight (Illusion of Competence): The student reviewed both sufficiently and at the
         optimal time, yet still suffered multiple forgotten errors during the exam. This points directly
         to passive review techniques (re-reading notes or glancing over solutions) which produce a false
         feeling of familiarity without building active retrieval memory pathways.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.INCREASE_REVIEW_DOSAGE`.
    2. Target: 60 minutes (`target_minutes = 60`).
    3. Action Text (Computational Discipline):
       "تغییر شیوه مرور از روخوانی پاسخ‌ها به حل مستقل تیپ‌تست‌های کلیدی بدون نگاه به پاسخ‌نامه (اختصاص 30 دقیقه در هر هفته (در مجموع 60 دقیقه برای دو هفته آینده))"
    4. Headline: "نیاز به تغییر روش مرور از روخوانی به بازیابی فعال".
    5. Chart: Ratio comparison in MINUTES comparing student's 60 logged review minutes against the 30-minute standard dosage.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="امیر",
                    last_name="رضایی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 5 days before exam (Oct 5): 30 min review + 70 min study = 100 min total
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=70,
                    review_minutes=30,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # 2 days before exam (Oct 8, in 48h window): 30 min review + 70 min study = 100 min total
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 8),
                    catalog_id=math_catalog_id,
                    study_minutes=70,
                    review_minutes=30,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # Balanced week 2 study volume on Oct 12: 200 min study volume
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 12),
                    catalog_id=math_catalog_id,
                    study_minutes=200,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=2,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.GHALAMCHI,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون جامع قلم‌چی",
                    exam_date=date(2026, 10, 10),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 11,
                            "wrong_count": 6,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 3},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id
            )

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            assert sig.category is domain.InsightCategory.BOTTLENECK
            assert (
                sig.prescription_type is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE
            )
            assert (
                sig.headline == "نیاز به تغییر روش مرور از روخوانی به بازیابی فعال"
            )
            assert "تغییر شیوه مرور از روخوانی پاسخ‌ها" in sig.action_text
            assert "حل مستقل تیپ‌تست‌های کلیدی" in sig.action_text

            assert sig.chart is not None
            assert sig.chart.chart_type is domain.ChartType.RATIO_COMPARISON
            assert sig.chart.unit == "MINUTES"
            assert sig.chart.student_value == 60.0
            assert sig.chart.recommended_value == 30.0
            assert sig.chart.labels == (
                "دقایق مرور ثبت‌شده شما",
                "حداقل زمان مرور مورد نیاز",
            )

            assert sig.diagnostic_facts.get("prior_7d_review_minutes") == 60
            assert sig.diagnostic_facts.get("pre_exam_review_minutes") == 30
            assert sig.diagnostic_facts.get("pre_exam_review_ratio") == 0.5
            assert sig.diagnostic_facts.get("standard_review_dosage") == 30
            assert sig.diagnostic_facts.get("prescribed_target_minutes") == 60
            assert sig.diagnostic_facts.get("discipline") == "computational"
            assert sig.diagnostic_facts.get("forgotten_errors") == 3
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_ebbinghaus_decay_discipline_specific_action_texts(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 4: Discipline-specific pedagogical action texts (Computational vs Memorizing).

    Clinical Pedagogical Rationale:
    -------------------------------
    - Computational subjects (Mathematics, Physics):
      * Problem-solving disciplines rely on procedural recall, formula manipulation, and archetype patterns.
      * Remedy focuses on re-solving flagged questions and formula retrieval.
      * Action text must prescribe "حل مجدد تست‌های علامت‌دار" or "بازخوانی فرمول‌ها".
    - Memorizing/Conceptual subjects (Biology, Chemistry, Humanities):
      * Fact-dense and concept-heavy disciplines rely on semantic memory, associative recall, and covering notes.
      * Remedy focuses on self-explanation and active recall drills ("بازیابی فعال").
      * Action text must prescribe "تثبیت نکات کلیدی" or "پوشاندن متن و یادآوری فعال نکات".

    Test Execution:
    ---------------
    - Simultaneously evaluates a computational subject (Mathematics) and a memorizing subject
      ("زیست‌شناسی" seeded via `seed_biology_subject`).
    - Verifies that `is_computational_subject` correctly classifies Mathematics as computational
      and Biology as memorizing, emitting targeted clinical action texts for each.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="نیما",
                    last_name="حسینی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )
                biology_catalog_id = await seed_biology_subject(session, at=now)

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # Math: 15 min review (deficit < 30 dosage)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 4),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=15,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 11),
                    catalog_id=math_catalog_id,
                    study_minutes=75,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # Biology: 15 min review (deficit < 30 dosage)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 4),
                    catalog_id=biology_catalog_id,
                    study_minutes=60,
                    review_minutes=15,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 11),
                    catalog_id=biology_catalog_id,
                    study_minutes=75,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون آزمایشی سنجش",
                    exam_date=date(2026, 10, 8),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 10,
                            "wrong_count": 7,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 3},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                        {
                            "subject_id": str(biology_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 11,
                            "wrong_count": 6,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 3},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id
            )

            # Computational verification (Mathematics)
            sig_math = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
                and s.catalog_id == math_catalog_id
            )
            assert sig_math.diagnostic_facts.get("discipline") == "computational"
            assert "حل مجدد تست‌های علامت‌دار" in sig_math.action_text
            assert "تثبیت نکات کلیدی" not in sig_math.action_text

            # Memorizing verification (Biology)
            sig_bio = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
                and s.catalog_id == biology_catalog_id
            )
            assert sig_bio.diagnostic_facts.get("discipline") == "memorizing"
            assert "تثبیت نکات کلیدی" in sig_bio.action_text
            assert "حل مجدد تست‌های علامت‌دار" not in sig_bio.action_text
            assert (
                "افزایش واحدهای مطالعاتی مرور در برنامه هفتگی و تثبیت نکات کلیدی"
                in sig_bio.action_text
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_ebbinghaus_decay_multi_exam_timeline_independent_windows(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 5: Multi-exam timeline with per-exam independent windows and stability classification.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Multi-Exam Timeline Setup:
       - Exam 1 on Oct 6 ("آزمون مرحله اول"): Student logged 3 `FORGOTTEN` errors in Mathematics.
       - Exam 2 on Oct 13 ("آزمون مرحله دوم"): Student achieved 0 `FORGOTTEN` errors in Mathematics.
    2. Independent Evaluation Windows:
       - The engine evaluates independent 7-day and 48-hour review windows anchored to each specific exam date.
       - For Exam 1 (Oct 6): 0 review minutes logged in prior 7 days -> Triggers `EBBINGHAUS_DECAY`.
       - For Exam 2 (Oct 13): 0 forgotten errors -> Evaluator classifies outcome as `is_clean = True`.
    3. Multi-Exam Stability Outcome:
       - Because the pattern triggered in Exam 1 but performance was clean in Exam 2,
         the engine classifies stability as `PatternStability.FLUCTUATING`.
       - `triggered_exams` captures ("آزمون مرحله اول",).
       - `clean_exams` captures ("آزمون مرحله دوم",).
       - Mark impact is retained from Exam 1 (3.0 marks).
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="زهرا",
                    last_name="احمدی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # Study telemetry: 80 mins study on Oct 2, 0 review minutes
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 2),
                    catalog_id=math_catalog_id,
                    study_minutes=80,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # Study telemetry: 80 mins study on Oct 10, 30 min review
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 10),
                    catalog_id=math_catalog_id,
                    study_minutes=50,
                    review_minutes=30,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                exam_id_1 = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id_1,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون مرحله اول",
                    exam_date=date(2026, 10, 6),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 10,
                            "wrong_count": 6,
                            "unanswered_count": 4,
                            "reasons_count": {"FORGOTTEN": 3},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                exam_id_2 = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id_2,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.GHALAMCHI,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون مرحله دوم",
                    exam_date=date(2026, 10, 13),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 70.0,
                            "total_questions": 20,
                            "correct_count": 14,
                            "wrong_count": 4,
                            "unanswered_count": 2,
                            "reasons_count": {"SOLVING_OR_CALCULATION_ERROR": 2},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id_1, exam_id_2),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id
            )

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            assert sig.stability is domain.PatternStability.FLUCTUATING
            assert sig.diagnostic_facts.get("intra_period_trend") == (
                domain.IntraPeriodTrend.IMPROVING.value
            )
            assert sig.triggered_exams == ("آزمون مرحله اول",)
            assert sig.clean_exams == ("آزمون مرحله دوم",)
            assert sig.mark_impact == 3.0
            assert sig.target_minutes == 30
            assert "تثبیت روند رو به بهبود اخیر" in sig.action_text
            assert sig.prescription_type is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_ebbinghaus_decay_flexible_period_weekly_volume_normalization(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 6: Flexible-period weekly study volume normalization for adaptive review dosage.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Study Volume Telemetry Evidence (21-day reporting period: Oct 1 to Oct 21):
       - Oct 3: Student logged 600 minutes of Mathematics study (500 study + 100 timed questions).
       - Oct 11: Student logged 300 minutes of Mathematics study.
       - Oct 19: Student logged 150 minutes of Mathematics study.
       - Total study across the 21-day window = 1050 minutes.
       - `calculate_weekly_study_minutes` normalizes linearly to a 7-day rate:
         round(1050 * 7 / 21) = 350 min/week (rather than dividing by 2 or bucketing into 2 weeks).
    2. Prescription Recommendation Rationale:
       - Review Target Dosage Calculation:
         * 18% of 350 minutes = 63 minutes -> rounded to 15-minute increment = 60 min weekly.
         * Total 2-week prescribed target = 60 * 2 = 120 minutes.
       - Action Text embeds `format_prescription_target_text(120)`:
         "اختصاص 60 دقیقه در هر هفته (در مجموع 120 دقیقه برای دو هفته آینده)"
       - No legacy `weekly_variance_detected` or `variance_note` keys are emitted.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 21)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="مهدی",
                    last_name="کاظمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # Week 1 on Oct 3: 500 min study + 100 min timed question practice = 600 min
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 3),
                    catalog_id=math_catalog_id,
                    study_minutes=500,
                    review_minutes=0,
                    timed_question_minutes=100,
                    practice_question_minutes=0,
                    question_blocks_executed_count=3,
                )

                # Week 2 on Oct 11: 300 min study
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 11),
                    catalog_id=math_catalog_id,
                    study_minutes=300,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # Week 3 on Oct 19: 150 min study (Total over 21 days = 1050 min -> 350 min/week)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 19),
                    catalog_id=math_catalog_id,
                    study_minutes=150,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون نهایی دوره",
                    exam_date=date(2026, 10, 21),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 10,
                            "wrong_count": 7,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 4},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(report_id)

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            assert sig.target_minutes == 120
            assert "weekly_variance_detected" not in sig.diagnostic_facts
            assert "variance_note" not in sig.diagnostic_facts
            assert sig.diagnostic_facts.get("standard_review_dosage") == 60
            assert sig.diagnostic_facts.get("prescribed_target_minutes") == 120
            assert "اختصاص 60 دقیقه در هر هفته" in sig.action_text
            assert "در مجموع 120 دقیقه برای دو هفته آینده" in sig.action_text
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_ebbinghaus_decay_minimum_threshold_non_trigger(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 7: Minimum mistake threshold noise-floor suppression.

    Clinical Pattern Suppression Rationale:
    ---------------------------------------
    - If `FORGOTTEN` errors < 2, the signal is considered isolated/statistically insignificant and must NOT trigger,
      even when 0 review minutes were logged.
    - Cross-pattern prioritization when >= 2 errors occur is handled downstream by `curate_primary_bottlenecks_per_catalog`.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="فاطمه",
                    last_name="موسوی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 0 review minutes logged
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=0,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # Exam with only 1 FORGOTTEN error (below the >= 2 noise floor)
                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون جامع سنجش",
                    exam_date=date(2026, 10, 8),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 40.0,
                            "total_questions": 20,
                            "correct_count": 8,
                            "wrong_count": 11,
                            "unanswered_count": 1,
                            "reasons_count": {
                                "FORGOTTEN": 1,
                                "QUESTION_READING_OR_COMPREHENSION_ERROR": 5,
                                "SOLVING_OR_CALCULATION_ERROR": 4,
                            },
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(report_id)

            # EBBINGHAUS_DECAY should be suppressed by the < 2 minimum threshold
            assert not any(
                s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
                for s in prepared.detected_signals
            )
            assert not any(
                s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
                for s in prepared.sections
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_regressing_bottleneck_beats_improving_bottleneck_in_curation(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 7: Active REGRESSING bottleneck (Exam 2 failure) takes priority over IMPROVING bottleneck (fixed in Exam 2)."""
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, _, bio_catalog_id = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="مهسا",
                    last_name="جعفری",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 3),
                    catalog_id=bio_catalog_id,
                    study_minutes=120,
                    review_minutes=0,
                    question_blocks_executed_count=1,
                )
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 10),
                    catalog_id=bio_catalog_id,
                    study_minutes=120,
                    review_minutes=45,
                    question_blocks_executed_count=1,
                )

                # Exam 1 (Oct 6): 5 FORGOTTEN, 0 POOR_TIME_MANAGEMENT
                exam_id_1 = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id_1,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون مرحله اول",
                    exam_date=date(2026, 10, 6),
                    subjects=[
                        {
                            "subject_id": str(bio_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 30,
                            "correct_count": 18,
                            "wrong_count": 9,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 5},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                # Exam 2 (Oct 13): 0 FORGOTTEN (IMPROVING!), 4 POOR_TIME_MANAGEMENT (REGRESSING!)
                exam_id_2 = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id_2,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.GHALAMCHI,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون مرحله دوم",
                    exam_date=date(2026, 10, 13),
                    subjects=[
                        {
                            "subject_id": str(bio_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 30,
                            "correct_count": 20,
                            "wrong_count": 7,
                            "unanswered_count": 3,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 4},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id_1, exam_id_2),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(report_id)

            # Both patterns detected with opposite intra-period trends
            ebb_sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            speed_sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert ebb_sig.diagnostic_facts.get("intra_period_trend") == (
                domain.IntraPeriodTrend.IMPROVING.value
            )
            assert speed_sig.diagnostic_facts.get("intra_period_trend") == (
                domain.IntraPeriodTrend.REGRESSING.value
            )

            # Curated primary bottleneck must select REGRESSING SPEED_DEFICIT over IMPROVING EBBINGHAUS_DECAY
            assert len(prepared.curated_signals) == 1
            assert prepared.curated_signals[0].pattern_type is domain.PatternType.SPEED_DEFICIT
            assert prepared.curated_signals[0].diagnostic_facts.get("intra_period_trend") == (
                domain.IntraPeriodTrend.REGRESSING.value
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())
