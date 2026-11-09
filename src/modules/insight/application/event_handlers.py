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
from ..infra import PostgresInsightRepository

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
            # TODO - Don't you think we need to lock rows because multiple sessions can be completed at the same time? Otherwise, we may have race conditions and lost updates.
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

        # Evaluate clinical outcomes for active/pending prescriptions on tested subjects
        student_id = domain.UserId(event.student_id)
        current_exam_id = domain.ExamAnalysisId(event.exam_analysis_id)

        # TODO - Don't you think we need to lock rows because multiple sessions can be completed at the same time? Otherwise, we may have race conditions and lost updates.
        ledger = await repo.get_habit_ledger(session, student_id=student_id)
        ledger_updated = False

        for s in subjects_data:
            cat_id = domain.CatalogId(UUID(str(s["subject_id"])))
            reasons = s["reasons_count"]

            current_poor_time = int(reasons.get("POOR_TIME_MANAGEMENT", 0))
            prev_poor_time = await repo.get_previous_exam_subject_reason_count(
                session,
                student_id=student_id,
                catalog_id=cat_id,
                reason="POOR_TIME_MANAGEMENT",
                exclude_exam_id=current_exam_id,
            )
            time_outcome = domain.classify_prescription_outcome(
                previous_error_count=prev_poor_time,
                current_error_count=current_poor_time,
            )

            if ledger.evaluate_prescription_outcome(
                target_catalog_id=cat_id,
                prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                outcome_status=time_outcome,
                at=event.occurred_at,
            ):
                ledger_updated = True

            if ledger.evaluate_prescription_outcome(
                target_catalog_id=cat_id,
                prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                outcome_status=time_outcome,
                at=event.occurred_at,
            ):
                ledger_updated = True

            if current_poor_time == 0:
                speed_pattern = ledger.patterns.get(
                    (domain.PatternType.SPEED_DEFICIT, cat_id)
                )
                if (
                    speed_pattern is not None
                    and speed_pattern.status is not domain.PatternStatus.RESOLVED
                ):
                    ledger.record_clean_exam(
                        pattern_type=domain.PatternType.SPEED_DEFICIT,
                        catalog_id=cat_id,
                        at=event.occurred_at,
                    )
                    ledger_updated = True
            else:
                if ledger.reset_clean_count(
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=cat_id,
                ):
                    ledger_updated = True

            current_forgotten = int(reasons.get("FORGOTTEN", 0))
            prev_forgotten = await repo.get_previous_exam_subject_reason_count(
                session,
                student_id=student_id,
                catalog_id=cat_id,
                reason="FORGOTTEN",
                exclude_exam_id=current_exam_id,
            )
            review_outcome = domain.classify_prescription_outcome(
                previous_error_count=prev_forgotten,
                current_error_count=current_forgotten,
            )

            if ledger.evaluate_prescription_outcome(
                target_catalog_id=cat_id,
                prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
                outcome_status=review_outcome,
                at=event.occurred_at,
            ):
                ledger_updated = True

            if ledger.evaluate_prescription_outcome(
                target_catalog_id=cat_id,
                prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                outcome_status=review_outcome,
                at=event.occurred_at,
            ):
                ledger_updated = True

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
                        at=event.occurred_at,
                    )
                    ledger_updated = True
            else:
                if ledger.reset_clean_count(
                    pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=cat_id,
                ):
                    ledger_updated = True

            # Credit pre-exam review minutes toward ANCHOR_PRE_EXAM_REVIEW prescriptions
            pre_exam_rev_mins = await repo.get_pre_exam_review_minutes(
                session,
                student_id=student_id,
                catalog_id=cat_id,
                exam_date=exam_date,
                window_days=3,
            )
            if pre_exam_rev_mins > 0 and ledger.increment_prescription_progress(
                target_catalog_id=cat_id,
                prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                minutes=pre_exam_rev_mins,
                at=event.occurred_at,
            ):
                ledger_updated = True

        if ledger_updated:
            await repo.save_habit_ledger(session, ledger=ledger)
