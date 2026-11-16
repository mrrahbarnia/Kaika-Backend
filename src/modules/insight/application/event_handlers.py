from datetime import datetime
from uuid import UUID

from uuid6 import uuid7

from src.modules.events import (
    EventHandlerContext,
    register_event,
    register_handler,
)
from src.modules.exam_analysis.domain import ExamAnalysisCompleted
from src.modules.study.domain import StudySessionCompleted
from src.modules.study_planning.domain import (
    QuestionReportSubmitted,
    StudyBlockSessionCompleted,
)

from .. import domain
from ..infra import CompletedExamRecord, PostgresInsightRepository

register_event(domain.InsightReportAwaitingCounselor)
register_event(domain.InsightReportPublished)
register_event(domain.StudentExamAnalysisNudgeRequested)


@register_handler(StudyBlockSessionCompleted)
async def handle_study_block_session_completed(
    event: StudyBlockSessionCompleted,
    context: EventHandlerContext,
) -> None:
    if event.duration_minutes <= 0:
        return

    handler_name = "insight.handle_study_block_session_completed"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        student_id = domain.UserId(event.student_id)
        catalog_id = domain.CatalogId(event.catalog_id)
        date = event.plan_date
        duration = event.duration_minutes

        domain_block_kind = domain.TelemetryBlockKind(event.block_kind.value)
        domain_question_mode = (
            domain.TelemetryQuestionMode(event.question_mode.value)
            if event.question_mode is not None
            else None
        )

        breakdown = domain.classify_block_telemetry(
            block_kind=domain_block_kind,
            question_mode=domain_question_mode,
            duration_minutes=duration,
        )

        await repo.upsert_daily_telemetry(
            session,
            id=domain.DailyTelemetryId(uuid7()),
            student_id=student_id,
            date=date,
            catalog_id=catalog_id,
            planned_minutes=0,
            actual_minutes=duration,
            unplanned_minutes=0,
            study_minutes=breakdown.study_minutes,
            review_minutes=breakdown.review_minutes,
            video_minutes=breakdown.video_minutes,
            timed_question_minutes=breakdown.timed_question_minutes,
            practice_question_minutes=breakdown.practice_question_minutes,
            educational_question_minutes=breakdown.educational_question_minutes,
            exam_question_minutes=breakdown.exam_question_minutes,
            question_blocks_executed_count=breakdown.question_blocks_executed_count,
        )

        prescription_type = domain.resolve_prescription_remedy(
            block_kind=domain_block_kind,
            question_mode=domain_question_mode,
        )

        if prescription_type is not None:
            ledger = await repo.get_habit_ledger(session, student_id=student_id)
            if ledger.increment_prescription_progress(
                target_catalog_id=catalog_id,
                minutes=duration,
                at=event.occurred_at,
                prescription_type=prescription_type,
            ):
                await repo.save_habit_ledger(session, ledger=ledger)


@register_handler(StudySessionCompleted)
async def handle_study_session_completed(
    event: StudySessionCompleted,
    context: EventHandlerContext,
) -> None:
    if (event.plan_block_id is not None) or (event.started_at is None):
        return

    duration = max(0, int((event.completed_at - event.started_at).total_seconds() / 60))
    if duration <= 0:
        return

    handler_name = "insight.handle_study_session_completed"
    date = event.completed_at.astimezone(domain.TEHRAN).date()
    student_id = domain.UserId(event.user_id)
    catalog_id = (
        domain.CatalogId(event.catalog_id) if event.catalog_id is not None else None
    )

    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.upsert_daily_telemetry(
            session,
            id=domain.DailyTelemetryId(uuid7()),
            student_id=student_id,
            date=date,
            catalog_id=catalog_id,
            planned_minutes=0,
            actual_minutes=duration,
            unplanned_minutes=duration,
            study_minutes=duration,
        )


@register_handler(QuestionReportSubmitted)
async def handle_question_report_submitted(
    event: QuestionReportSubmitted,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_question_report_submitted"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.upsert_block_question_result(
            session,
            block_id=event.block_id,
            student_id=domain.UserId(event.student_id),
            date=event.plan_date,
            catalog_id=domain.CatalogId(event.catalog_id),
            question_mode=domain.TelemetryQuestionMode(event.question_mode.value),
            attempted_count=event.actual_question_count,
            correct_count=event.correct_question_count,
            wrong_count=event.wrong_question_count,
            unanswered_count=event.unanswered_question_count,
        )


def _extract_previous_exam_reasons(
    previous_exam: CompletedExamRecord | None,
) -> dict[domain.CatalogId, domain.ReasonsCountDict] | None:
    if previous_exam is None:
        return None

    counts: dict[domain.CatalogId, domain.ReasonsCountDict] = {}
    for s in previous_exam.subjects:
        counts[domain.CatalogId(UUID(str(s["subject_id"])))] = (
            s.get("reasons_count") or {}
        )
        for top in s.get("topics", []):
            counts[domain.CatalogId(UUID(str(top["topic_id"])))] = (
                top.get("reasons_count") or {}
            )

    return counts


def _evaluate_catalog_clinical_outcomes(
    *,
    ledger: domain.StudentHabitLedger,
    cat_id: domain.CatalogId,
    reasons: domain.ReasonsCountDict,
    prev_reasons_map: dict[domain.CatalogId, domain.ReasonsCountDict] | None,
    pre_exam_rev_mins: int,
    occurred_at: datetime,
) -> bool:
    updated = False
    current_poor_time = int(reasons.get("POOR_TIME_MANAGEMENT", 0))

    if prev_reasons_map is None or cat_id not in prev_reasons_map:
        prev_poor_time: int | None = None
        prev_forgotten: int | None = None
    else:
        prev_cat_reasons = prev_reasons_map[cat_id]
        val_time = prev_cat_reasons.get("POOR_TIME_MANAGEMENT")
        prev_poor_time = int(val_time) if val_time is not None else 0
        val_forgotten = prev_cat_reasons.get("FORGOTTEN")
        prev_forgotten = int(val_forgotten) if val_forgotten is not None else 0

    time_outcome = domain.classify_prescription_outcome(
        previous_error_count=prev_poor_time,
        current_error_count=current_poor_time,
    )

    if ledger.evaluate_prescription_outcome(
        target_catalog_id=cat_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        outcome_status=time_outcome,
        at=occurred_at,
    ):
        updated = True

    if ledger.evaluate_prescription_outcome(
        target_catalog_id=cat_id,
        prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        outcome_status=time_outcome,
        at=occurred_at,
    ):
        updated = True

    if current_poor_time == 0:
        speed_pattern = ledger.patterns.get((domain.PatternType.SPEED_DEFICIT, cat_id))
        if (
            speed_pattern is not None
            and speed_pattern.status is not domain.PatternStatus.RESOLVED
        ):
            ledger.record_clean_exam(
                pattern_type=domain.PatternType.SPEED_DEFICIT,
                catalog_id=cat_id,
                at=occurred_at,
            )
            updated = True
    else:
        if ledger.reset_clean_count(
            pattern_type=domain.PatternType.SPEED_DEFICIT,
            catalog_id=cat_id,
        ):
            updated = True

    current_forgotten = int(reasons.get("FORGOTTEN", 0))
    review_outcome = domain.classify_prescription_outcome(
        previous_error_count=prev_forgotten,
        current_error_count=current_forgotten,
    )

    if ledger.evaluate_prescription_outcome(
        target_catalog_id=cat_id,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        outcome_status=review_outcome,
        at=occurred_at,
    ):
        updated = True

    if ledger.evaluate_prescription_outcome(
        target_catalog_id=cat_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        outcome_status=review_outcome,
        at=occurred_at,
    ):
        updated = True

    if current_forgotten == 0:
        ebbinghaus_pattern = ledger.patterns.get(
            (domain.PatternType.EBBINGHAUS_DECAY, cat_id)
        )
        if (
            ebbinghaus_pattern is not None
            and ebbinghaus_pattern.status is not domain.PatternStatus.RESOLVED
        ):
            ledger.record_clean_exam(
                pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                catalog_id=cat_id,
                at=occurred_at,
            )
            updated = True
    else:
        if ledger.reset_clean_count(
            pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
            catalog_id=cat_id,
        ):
            updated = True

    if pre_exam_rev_mins > 0 and ledger.increment_prescription_progress(
        target_catalog_id=cat_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        minutes=pre_exam_rev_mins,
        at=occurred_at,
    ):
        updated = True

    return updated


@register_handler(ExamAnalysisCompleted)
async def handle_exam_analysis_completed(
    event: ExamAnalysisCompleted,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_exam_analysis_completed"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        exam_date = event.exam_date or event.occurred_at.date()
        subjects_data = domain.normalize_exam_subjects(event.subjects)

        await repo.record_completed_exam(
            session,
            exam_analysis_id=domain.ExamAnalysisId(event.exam_analysis_id),
            student_id=domain.UserId(event.student_id),
            exam_title=event.exam_title,
            exam_date=exam_date,
            subjects=subjects_data,
        )

        # Evaluate clinical outcomes for active/pending prescriptions on tested subjects & topics
        student_id = domain.UserId(event.student_id)
        current_exam_id = domain.ExamAnalysisId(event.exam_analysis_id)

        ledger = await repo.get_habit_ledger(session, student_id=student_id)
        ledger_updated = False

        # Set collection including subject and topic ID's
        tested_catalog_ids: set[domain.CatalogId] = set()
        for s in subjects_data:
            tested_catalog_ids.add(domain.CatalogId(UUID(str(s["subject_id"]))))
            for top in s.get("topics", []):
                tested_catalog_ids.add(domain.CatalogId(UUID(str(top["topic_id"]))))

        # TODO - There is a logic issue here, What if the distance between the current exam and previous exam is for example 1 day? In that case, There is a trivial time between two exams, So we cannot evaluate the clinical outcomes for the current exam. We need to consider a time window between two exams to evaluate the clinical outcomes. For example, if the distance between two exams is less than 7 days, we should not evaluate the clinical outcomes for the current exam. We need to discuss this with the product team and come up with a solution.
        prev_exam = await repo.get_latest_completed_exam(
            session,
            student_id=student_id,
            exclude_exam_id=current_exam_id,
        )
        prev_reasons_map = _extract_previous_exam_reasons(prev_exam)

        anchor_catalog_ids: list[domain.CatalogId] = [
            p.target_catalog_id
            for p in ledger.prescriptions
            if p.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
            and p.compliance_status is domain.ComplianceStatus.PENDING
            and p.target_catalog_id in tested_catalog_ids
        ]
        pre_exam_rev_mins_map: dict[domain.CatalogId, int] = {}
        if anchor_catalog_ids:
            pre_exam_rev_mins_map = await repo.get_pre_exam_review_minutes_map(
                session,
                student_id=student_id,
                catalog_ids=anchor_catalog_ids,
                exam_date=exam_date,
                window_days=3,
            )

        for s in subjects_data:
            course_cat_id = domain.CatalogId(UUID(str(s["subject_id"])))
            course_updated = _evaluate_catalog_clinical_outcomes(
                ledger=ledger,
                cat_id=course_cat_id,
                reasons=s["reasons_count"],
                prev_reasons_map=prev_reasons_map,
                pre_exam_rev_mins=pre_exam_rev_mins_map.get(course_cat_id, 0),
                occurred_at=event.occurred_at,
            )
            if course_updated:
                ledger_updated = True

            for top in s.get("topics", []):
                top_cat_id = domain.CatalogId(UUID(str(top["topic_id"])))
                topic_updated = _evaluate_catalog_clinical_outcomes(
                    ledger=ledger,
                    cat_id=top_cat_id,
                    reasons=top["reasons_count"],
                    prev_reasons_map=prev_reasons_map,
                    pre_exam_rev_mins=pre_exam_rev_mins_map.get(top_cat_id, 0),
                    occurred_at=event.occurred_at,
                )
                if topic_updated:
                    ledger_updated = True

        if ledger_updated:
            await repo.save_habit_ledger(session, ledger=ledger)
