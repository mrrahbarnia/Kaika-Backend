"""Speed Deficit (Poor Time Management) end-to-end tests across all clinical tiers and policies."""

import asyncio
import json
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa

from src.modules.insight import domain
from src.modules.insight.application import prompt_builder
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
    seed_insight_report,
    seed_student_account_and_profile,
    seed_student_pattern,
    seed_student_prescription,
)


@pytest.mark.e2e
def test_speed_deficit_fallback_claim_lifecycle(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 1: Fallback speed deficit detection and worker claim lifecycle.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Exam Evidence:
       - The student took two consecutive real exams ("آزمون ماز ۵ مهر" and "آزمون قلم‌چی ۱۹ مهر").
       - In both exams, significant errors in Mathematics were classified under the wrong reason
         `POOR_TIME_MANAGEMENT` (4 in exam 1, 3 in exam 2).
       - Because this condition repeats across multiple exams, the engine classifies it with
         `PatternStability.PERSISTENT` (clean_exams=()).
    3. Study Telemetry Evidence:
       - The student logged 80 minutes of Mathematics study (60 min general study + 20 min review)
         and completed only 1 brief question set with 5 attempted questions (< 20 questions minimum threshold).
       - Because question volume is below the empirical pace calculation threshold (< 20 questions),
         the engine falls back to baseline pacing recommendations with pace_ratio = None.
       - The student requires structured timed exposure to overcome exam time pressure.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ADD_TIMED_TESTS`.
    2. Target: 30 minutes (`target_minutes = 30`), calculated dynamically from weekly study volume.
    3. Action Text: Prescribes regular logging of quiz reports and dedicating 30 minutes weekly to timed sets.
    4. Clinical Objective:
       - The root cause of the student's exam time deficit is insufficient exposure to timed pacing
         during daily preparation.
       - The remedy prescribes scheduling structured weekly timed practice to train
         time-allocation instincts under exam-like constraints without causing student burnout.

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
                # 80 mins study (60 min study + 20 min review), brief question practice
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=10,
                    practice_question_minutes=0,
                    question_blocks_executed_count=2,
                )

                # Less than 20 questions attempted (5 questions) -> triggers fallback path
                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=5,
                    correct_count=3,
                    wrong_count=2,
                    unanswered_count=0,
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
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 4},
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
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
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
            subject_name, _ = prepared.catalog_names[math_catalog_id]
            assert "ریاضی" in subject_name

            assert len(prepared.detected_signals) >= 1
            speed_sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert speed_sig.category is domain.InsightCategory.BOTTLENECK
            assert (
                speed_sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            )
            assert speed_sig.stability is domain.PatternStability.PERSISTENT
            assert set(speed_sig.triggered_exams) == {
                "آزمون ماز ۵ مهر",
                "آزمون قلم‌چی ۱۹ مهر",
            }
            assert speed_sig.clean_exams == ()
            assert speed_sig.target_minutes == 30
            assert speed_sig.diagnostic_facts.get("pace_ratio") is None
            assert speed_sig.diagnostic_facts.get("standard_pace_seconds") == 90
            assert speed_sig.diagnostic_facts.get("prescribed_target_minutes") == 30
            assert speed_sig.headline == "کمبود تست‌های زمان‌دار و کنترل زمان"
            assert (
                "ثبت دقیق گزارش واحدهای تستی در برنامه" in speed_sig.action_text
            )

            assert len(prepared.sections) >= 1
            speed_section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert speed_section.category is domain.InsightCategory.BOTTLENECK
            assert (
                speed_section.recommendation.prescription_type
                is domain.PrescriptionType.ADD_TIMED_TESTS
            )
            assert speed_section.recommendation.target_minutes == 30
            assert speed_section.evidence.chart is not None
            assert speed_section.catalog_id == math_catalog_id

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
def test_speed_deficit_foundational_mastery_gate(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 2: Foundational Mastery Gate (<50% active practice accuracy overrules speed deficit).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Exam Evidence:
       - The student logged 4 error reasons of `POOR_TIME_MANAGEMENT` in their exam analysis.
    3. Habit & Mastery Evidence:
       - In active practice blocks (PRACTICE mode), the student attempted 20 questions but solved only 6 correctly.
       - The active testing mastery rate is 6 / 20 = 30.0%, falling severely below the 50% foundational threshold.
       - Clinical Insight: The student attributes exam errors to "running out of time", but their learning
         data reveals that fundamental conceptual gaps are the root bottleneck. Forcing timed tests on
         unmastered concepts causes cognitive overload and cements incorrect problem-solving habits.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE`.
    2. Target: 60 minutes (`target_minutes = 60`), dynamically allocated from weekly study volume.
    3. Action Text: Focus on untimed educational or practice tests to consolidate conceptual mastery.
    4. Chart: Ratio comparison comparing the student's 30% active practice mastery against the 50% threshold.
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
                    first_name="مهسا",
                    last_name="رضایی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 2 executed question blocks with 100 mins total (60 study + 20 review + 20 practice)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=0,
                    practice_question_minutes=20,
                    question_blocks_executed_count=2,
                )

                # Practice block results: 20 attempted, only 6 correct (30% < 50% gate)
                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.PRACTICE,
                    attempted_count=20,
                    correct_count=6,
                    wrong_count=14,
                    unanswered_count=0,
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
                    exam_title="آزمون سنجش ریاضی",
                    exam_date=date(2026, 10, 8),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 35.0,
                            "total_questions": 20,
                            "correct_count": 7,
                            "wrong_count": 11,
                            "unanswered_count": 2,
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
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id
            )

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                sig.prescription_type
                is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            assert sig.target_minutes == 60
            assert sig.chart.student_value == 30.0
            assert sig.chart.recommended_value == 50.0
            assert sig.chart.unit == "PERCENT"
            assert (
                sig.headline
                == "نیاز به تقویت یادگیری مفهومی و تست آموزشی یا تمرینی قبل از تست زمان‌دار"
            )
            assert (
                "تمرکز بر حل تست‌های آموزشی یا تمرینی بدون در نظر گرفتن زمان جهت تثبیت مفاهیم و الگوهای حل"
                in sig.action_text
            )
            assert sig.diagnostic_facts.get("foundational_accuracy") == 30.0
            assert sig.diagnostic_facts.get("prescribed_target_minutes") == 60

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                section.recommendation.prescription_type
                is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            assert section.recommendation.target_minutes == 60
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_tier1_minor_pace_deficit(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 3: Tier 1 Minor Pace Deficit (1.0x < pace_ratio <= 1.30x).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Pace Benchmark Context:
       - Grade 12 Experimental track Mathematics has a standard pace of 90 seconds per question.
    3. Measured Pace Evidence:
       - The student logged 20 timed questions in 2160 seconds (36 minutes).
       - Actual Pace = 2160 / 20 = 108.0 seconds per question.
       - Pace Ratio = 108.0 / 90.0 = 1.20x.
       - Pace Delta = 108.0 - 90.0 = +18.0 seconds per question.
       - Because 1.0x < 1.20x <= 1.30x, this is classified as Tier 1 (Minor Deficit).
       - The student possesses solid understanding (16/20 = 80% accuracy) but loses ~18 seconds per question.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ADD_TIMED_TESTS`.
    2. Target: 30 minutes (`target_minutes = 30`), personalized from student's study volume.
    3. Action Text: Includes practicing with the standard 90s time budget ("بر اساس زمان استاندارد (90 ثانیه)") and "زمان نقصانی" (time deduction technique).
    4. Headline: "بهبود سرعت تست‌زنی با زمان نقصانی".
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
                # Total study 116 mins (weekly 58 mins)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=36,
                    practice_question_minutes=0,
                    question_blocks_executed_count=2,
                )

                # 20 timed questions in 2160s (36 mins) -> 108s/q on standard 90s (1.20x)
                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=16,
                    wrong_count=4,
                    unanswered_count=0,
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
                    exam_title="آزمون گزینه دو ۲۳ مهر",
                    exam_date=date(2026, 10, 12),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 65.0,
                            "total_questions": 20,
                            "correct_count": 14,
                            "wrong_count": 5,
                            "unanswered_count": 1,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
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
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert sig.diagnostic_facts.get("pace_ratio") == 1.20
            assert sig.diagnostic_facts.get("standard_pace_seconds") == 90
            assert sig.diagnostic_facts.get("actual_pace_seconds") == 108.0
            assert sig.diagnostic_facts.get("pace_delta_seconds") == 18.0
            assert sig.diagnostic_facts.get("stepped_target_pace_seconds") is None
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            assert sig.target_minutes == 30
            assert sig.headline == "بهبود سرعت تست‌زنی با زمان نقصانی"
            assert (
                "اجرای تست‌های زمان‌دار در واحدهای تستی بر اساس زمان استاندارد (90 ثانیه) و تمرین زمان نقصانی"
                in sig.action_text
            )

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert section.recommendation.target_minutes == 30
            assert (
                section.evidence.metrics.diagnostic_facts.get("pace_delta_seconds")
                == 18.0
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_tier2_moderate_pace_deficit(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 4: Tier 2 Moderate Pace Deficit (1.30x < pace_ratio <= 1.70x).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Pace Benchmark Context:
       - Grade 12 Experimental track Mathematics standard pace: 90 seconds per question.
    3. Measured Pace Evidence:
       - The student logged 20 timed questions in 2700 seconds (45 minutes).
       - Actual Pace = 2700 / 20 = 135.0 seconds per question.
       - Pace Ratio = 135.0 / 90.0 = 1.50x.
       - Pace Delta = 135.0 - 90.0 = +45.0 seconds per question.
       - Because 1.30x < 1.50x <= 1.70x, this is classified as Tier 2 (Moderate Deficit).
       - Immediately forcing the student down to 90s would cause frustration and high error rates.
         Therefore, a stepped target of 125% of standard pace is calculated (round(90 * 1.25) = 112s).

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ADD_TIMED_TESTS`.
    2. Target: 45 minutes (`target_minutes = 45`), personalized from student's study volume.
    3. Action Text: Prescribes stepwise pace reduction toward 112 seconds and triage strategy ("ضربدر و منها").
    4. Headline: "بهبود پله‌ای سرعت تست‌زنی و مدیریت زمان".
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
                    first_name="امیررضا",
                    last_name="صادقی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # Total study 125 mins (weekly 62 mins)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=45,
                    practice_question_minutes=0,
                    question_blocks_executed_count=2,
                )

                # 20 timed questions in 2700s (45 mins) -> 135s/q on standard 90s (1.50x)
                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=16,
                    wrong_count=4,
                    unanswered_count=0,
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
                    exam_title="آزمون گاج ۲۴ مهر",
                    exam_date=date(2026, 10, 12),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 13,
                            "wrong_count": 5,
                            "unanswered_count": 2,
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
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id
            )

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert sig.diagnostic_facts.get("pace_ratio") == 1.50
            assert sig.diagnostic_facts.get("standard_pace_seconds") == 90
            assert sig.diagnostic_facts.get("actual_pace_seconds") == 135.0
            assert sig.diagnostic_facts.get("pace_delta_seconds") == 45.0
            assert sig.diagnostic_facts.get("stepped_target_pace_seconds") == 112
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            assert sig.target_minutes == 45
            assert sig.headline == "بهبود پله‌ای سرعت تست‌زنی و مدیریت زمان"
            assert (
                "کاهش پله‌ای زمان حل تست به سمت 112 ثانیه در واحدهای تستی و تمرین استراتژی ضربدر و منها"
                in sig.action_text
            )

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert section.recommendation.target_minutes == 45
            assert (
                section.evidence.metrics.diagnostic_facts.get(
                    "stepped_target_pace_seconds"
                )
                == 112
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_tier3_severe_pace_deficit(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 5: Tier 3 Severe Pace Deficit (pace_ratio > 1.70x).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Pace Benchmark Context:
       - Grade 12 Experimental track Mathematics standard pace: 90 seconds per question.
    3. Measured Pace Evidence:
       - The student logged 20 timed questions in 3600 seconds (60 minutes).
       - Actual Pace = 3600 / 20 = 180.0 seconds per question.
       - Pace Ratio = 180.0 / 90.0 = 2.0x.
       - Pace Delta = 180.0 - 90.0 = +90.0 seconds per question.
       - Because 2.0x > 1.70x, this is classified as Tier 3 (Severe Pace Deficit).
       - Taking twice the allocated exam time indicates that the student has not internalized
         question typology or calculation shortcuts. Forcing timed testing here leads to panic.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE`.
    2. Target: 60 minutes (`target_minutes = 60`), personalized from student's study volume.
    3. Action Text: "حل مجموعه‌های تستی با زمان آزاد برای یادگیری تیپ‌بندی و افزایش سرعت محاسبات".
    4. Headline: "چالش جدی در سرعت حل و نیاز به تسلط بر الگوهای تست".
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

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # Total study 140 mins (weekly 70 mins)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 7),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=60,
                    practice_question_minutes=0,
                    question_blocks_executed_count=2,
                )

                # 20 timed questions in 3600s (60 mins) -> 180s/q on standard 90s (2.0x)
                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 7),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=15,
                    wrong_count=5,
                    unanswered_count=0,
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
                    exam_title="آزمون قلم‌چی ۲۶ مهر",
                    exam_date=date(2026, 10, 13),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 11,
                            "wrong_count": 6,
                            "unanswered_count": 3,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 5},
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
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert sig.diagnostic_facts.get("pace_ratio") == 2.0
            assert sig.diagnostic_facts.get("standard_pace_seconds") == 90
            assert sig.diagnostic_facts.get("actual_pace_seconds") == 180.0
            assert sig.diagnostic_facts.get("pace_delta_seconds") == 90.0
            assert (
                sig.prescription_type
                is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            assert sig.target_minutes == 60
            assert sig.headline == "چالش جدی در سرعت حل و نیاز به تسلط بر الگوهای تست"
            assert (
                "حل مجموعه‌های تستی با زمان آزاد در واحدهای تستی برای یادگیری تیپ‌بندی و افزایش سرعت محاسبات"
                in sig.action_text
            )

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                section.recommendation.prescription_type
                is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            assert section.recommendation.target_minutes == 60
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_unreported_blocks_encouragement_policy(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 6: Encouragement Policy with Unreported Blocks & Empirical Pace Calculation.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Telemetry Compliance Gap:
       - In daily study telemetry, the student completed 3 question blocks in the study room
         (`question_blocks_executed_count = 3`, 90 minutes total).
       - However, the student submitted only 1 question result report (`reported_blocks_count = 1`).
       - Unreported blocks count = 3 - 1 = 2 unreported blocks.
    3. Empirical Pace Calculation:
       - The single reported block contained 20 questions in 2700 seconds (45 minutes).
       - Actual pace = 2700 / 20 = 135.0 seconds per question on 90s standard Math.
       - Pace Ratio = 1.50x (Tier 2 Moderate Deficit).
       - Rather than discarding this data, Kaika calculates the empirical pace ratio (1.50x),
         prescribes Tier 2 stepped pacing (112s), AND surfaces `unreported_blocks_count = 2`
         in the diagnostic facts and section evidence to constructively encourage logging all blocks.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ADD_TIMED_TESTS`.
    2. Target: 45 minutes (`target_minutes = 45`).
    3. Verification: Asserts `unreported_blocks_count == 2`, `pace_ratio == 1.50`, and stepped target 112s.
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
                    last_name="تقوی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 3 executed question blocks in study room, but only 1 reported in app
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 8),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=45,
                    practice_question_minutes=0,
                    question_blocks_executed_count=3,
                )

                # The 1 reported block has 20 questions in 2700s (45m) -> 135s/q on 90s Math (1.50x)
                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 8),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=16,
                    wrong_count=4,
                    unanswered_count=0,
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
                    exam_title="آزمون سنجش ۲۷ مهر",
                    exam_date=date(2026, 10, 13),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 58.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 6,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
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
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            # Verifies both unreported block encouragement AND empirical pace ratio calculation
            assert sig.diagnostic_facts.get("unreported_blocks_count") == 2
            assert sig.diagnostic_facts.get("pace_ratio") == 1.50
            assert sig.diagnostic_facts.get("actual_pace_seconds") == 135.0
            assert sig.diagnostic_facts.get("standard_pace_seconds") == 90
            assert sig.diagnostic_facts.get("pace_delta_seconds") == 45.0
            assert sig.diagnostic_facts.get("stepped_target_pace_seconds") == 112
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                section.evidence.metrics.diagnostic_facts.get("unreported_blocks_count")
                == 2
            )
            assert section.evidence.metrics.diagnostic_facts.get("pace_ratio") == 1.50
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_foundational_mastery_progression_with_previous_prescription(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 7: Clinical Progression Gate with Active Previous Foundational Prescription.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Historical Baseline:
       - In the previous report cycle, the student had poor time management combined with low foundational mastery,
         receiving an active `STRENGTHEN_FOUNDATIONAL_PRACTICE` prescription.
    2. Progressive Evaluation Rule:
       - On this new exam cycle, the student still logs `POOR_TIME_MANAGEMENT` errors on Mathematics.
       - The Foundational Mastery Gate (>= 20 questions) counts ALL question modes including `EDUCATIONAL`.
       - Pace evaluation strictly measures active test-solving modes (`TIMED`, `PRACTICE`, `EXAM`),
         deliberately excluding untimed `EDUCATIONAL` (and `REVIEW`) blocks so thorough educational study
         never skews actual solving speed.
    3. Mastery Breakthrough & Pace Transition:
       - The student logged 20 educational questions in 1380s (16 correct = 80%) and 20 timed questions in 2640s (8 correct = 40%).
       - Across all modes, total accuracy is 24 / 40 = 60.0%, satisfying the foundational threshold (>= 50%).
       - Having established conceptual mastery, the gate now unlocks pace evaluation!
       - Measuring strictly the 20 timed questions in 2640s (44 minutes), actual pace is 2640s / 20 = 132.0s on standard 90s Math
         (pace ratio 1.47x -> Tier 2).
       - Prescribes `ADD_TIMED_TESTS` (target 45 minutes, stepped pace target 112s), successfully graduating the student
         from foundational remediation to stepped timed test pacing.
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
                    first_name="دانیال",
                    last_name="پیروز",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                prev_report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=prev_report_id,
                    student_id=student_id,
                    period_start_date=date(2026, 9, 25),
                    period_end_date=date(2026, 10, 8),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(),
                )

                # Seed pre-existing pattern tracker
                pattern_id = domain.PatternTrackerId(uuid4())
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    status=domain.PatternStatus.EMERGING,
                    detected_at=now,
                )

                # Seed pending STRENGTHEN_FOUNDATIONAL_PRACTICE prescription from previous cycle
                await seed_student_prescription(
                    session,
                    id=domain.PrescriptionId(uuid4()),
                    pattern_id=pattern_id,
                    report_id=prev_report_id,
                    prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                    target_minutes=90,
                    prescribed_at=datetime(2026, 10, 8, 12, 0, tzinfo=UTC),
                )

                # Total study 125 mins (weekly 62 mins)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 9),
                    catalog_id=math_catalog_id,
                    study_minutes=38,
                    review_minutes=20,
                    timed_question_minutes=44,
                    educational_question_minutes=23,
                    question_blocks_executed_count=2,
                )

                # Educational block: 20 attempted, 16 correct (80%)
                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 9),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.EDUCATIONAL,
                    attempted_count=20,
                    correct_count=16,
                    wrong_count=4,
                    unanswered_count=0,
                )

                # Timed block: 20 attempted, 8 correct, taking 2640s (132s/q on 90s Math -> 1.47x)
                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 9),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=8,
                    wrong_count=12,
                    unanswered_count=0,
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
                    exam_title="آزمون سنجش پیشرفته",
                    exam_date=date(2026, 10, 13),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 6,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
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
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            # Combined accuracy: (16 + 8) / 40 = 60.0% >= 50% gate -> UNLOCKS pace evaluation!
            # Pace excludes EDUCATIONAL (23m / 20q) and evaluates strictly TIMED (44m = 2640s / 20q):
            # 132.0s / 90s = 1.47x -> Tier 2!
            assert sig.diagnostic_facts.get("pace_ratio") == 1.47
            assert sig.diagnostic_facts.get("actual_pace_seconds") == 132.0
            assert sig.diagnostic_facts.get("standard_pace_seconds") == 90
            assert sig.diagnostic_facts.get("pace_delta_seconds") == 42.0
            assert sig.diagnostic_facts.get("stepped_target_pace_seconds") == 112
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            assert sig.target_minutes == 45
            assert sig.headline == "بهبود پله‌ای سرعت تست‌زنی و مدیریت زمان"
            assert (
                "کاهش پله‌ای زمان حل تست به سمت 112 ثانیه در واحدهای تستی و تمرین استراتژی ضربدر و منها"
                in sig.action_text
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_excludes_slow_educational_blocks_from_pace(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 8: Slow EDUCATIONAL blocks must not pollute actual_pace into a false Tier 3 deficit."""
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
                    first_name="کیان",
                    last_name="نوری",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 100 minutes spent thoroughly studying 25 EDUCATIONAL questions (240s/q)
                # and 0 minutes in TIMED / PRACTICE / EXAM modes.
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    educational_question_minutes=100,
                    question_blocks_executed_count=2,
                )

                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.EDUCATIONAL,
                    attempted_count=25,
                    correct_count=20,
                    wrong_count=5,
                    unanswered_count=0,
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
                    exam_title="آزمون قلم‌چی ۲۰ مهر",
                    exam_date=date(2026, 10, 12),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 13,
                            "wrong_count": 5,
                            "unanswered_count": 2,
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
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(report_id)

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            # 20 / 25 = 80% accuracy passes foundational gate;
            # EDUCATIONAL excluded from pace -> fallback ADD_TIMED_TESTS (NOT Tier 3!)
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            assert sig.diagnostic_facts.get("foundational_accuracy") is None
            assert sig.diagnostic_facts.get("pace_ratio") is None
            assert sig.diagnostic_facts.get("actual_pace_seconds") is None
            assert sig.headline == "کمبود تست‌های زمان‌دار و کنترل زمان"
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_difficulty_gap_fast_home_pace_with_exam_time_loss(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 9: Fast home pace (pace_ratio <= 1.0) alongside exam time-management loss triggers DIFFICULTY_GAP."""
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
                    first_name="آرش",
                    last_name="مهدوی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 20 timed questions in 20 minutes (1200s -> 60.0s/q on 90s Math -> pace_ratio = 0.67 <= 1.0)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=20,
                    question_blocks_executed_count=2,
                )

                await repo.upsert_block_question_result(
                    session,
                    block_id=domain.PlanBlockId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=16,
                    wrong_count=4,
                    unanswered_count=0,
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
                    exam_title="آزمون ماز ۲۰ مهر",
                    exam_date=date(2026, 10, 12),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 6,
                            "unanswered_count": 2,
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
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(report_id)

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            assert sig.diagnostic_facts.get("pace_ratio") == 0.67
            assert sig.diagnostic_facts.get("actual_pace_seconds") == 60.0
            assert sig.diagnostic_facts.get("standard_pace_seconds") == 90
            assert sig.diagnostic_facts.get("pace_delta_seconds") == -30.0
            assert sig.diagnostic_facts.get("stepped_target_pace_seconds") is None
            assert sig.target_minutes == 30
            assert (
                sig.headline
                == "تفاوت سطح دشواری تست‌های تمرینی با آزمون و نیاز به تست زمان‌دار چالشی"
            )
            assert (
                "اجرای تست‌های زمان‌دار با سوالات سطح آزمون و چالشی بر اساس زمان استاندارد (90 ثانیه)"
                in sig.action_text
            )

            # Verify prompt builder selects the difficulty_gap few-shot example
            user_prompt_json = prompt_builder.build_narrative_user_prompt(
                student_name=prepared.student_name,
                period_start=start_date,
                period_end=end_date,
                sections=tuple(prepared.sections),
                has_habit_telemetry=True,
                subjects=prepared.subjects,
                exam_titles=prepared.exam_titles,
                catalog_names=prepared.catalog_names,
            )
            payload = json.loads(user_prompt_json)
            examples = payload["targeted_few_shot_examples"]
            assert any(ex.get("sub_scenario") == "difficulty_gap" for ex in examples)
        finally:
            await engine.dispose()

    asyncio.run(scenario())
