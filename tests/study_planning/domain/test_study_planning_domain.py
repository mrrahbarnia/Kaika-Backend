from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4

import pytest

from src.modules.study_planning import domain

CREATED_AT = datetime(2026, 8, 27, 8, tzinfo=UTC)
PLAN_DATE = date(2026, 8, 29)


def interval(start: time, end: time) -> tuple[datetime, datetime]:
    return domain.resolve_block_interval(PLAN_DATE, start, end)


def activity_block(
    *, starts_at: datetime, ends_at: datetime, note: str | None = None
) -> domain.ActivityBlock:
    return domain.ActivityBlock(
        block_id=domain.PlanBlockId(uuid4()),
        starts_at=starts_at,
        ends_at=ends_at,
        activity_type=domain.ActivityType.REST,
        note=note,
    )


def study_block(
    *,
    starts_at: datetime,
    ends_at: datetime,
    material: domain.StudyMaterial = domain.StudyMaterial.TEXTBOOK,
    resource_ids: tuple[domain.ResourceId, ...] = (),
    note: str | None = None,
) -> domain.StudyBlock:
    return domain.StudyBlock(
        block_id=domain.PlanBlockId(uuid4()),
        starts_at=starts_at,
        ends_at=ends_at,
        catalog_id=domain.CatalogId(uuid4()),
        material=material,
        resource_ids=resource_ids,
        note=note,
    )


def other_todo(*, text: str = "Be happy today") -> domain.OtherTodo:
    return domain.OtherTodo(todo_id=domain.PlanTodoId(uuid4()), text=text)


def plan() -> domain.StudyPlan:
    student_id = domain.StudentId(uuid4())
    starts_at, ends_at = interval(time(10), time(11))
    return domain.StudyPlan(
        plan_id=domain.PlanId(uuid4()),
        student_id=student_id,
        source=domain.PlanSource.SELF,
        creator_id=domain.CreatorId(student_id),
        plan_date=PLAN_DATE,
        todos=(other_todo(),),
        blocks=(activity_block(starts_at=starts_at, ends_at=ends_at),),
        created_at=CREATED_AT,
    )


def test_resolves_tehran_clocks_to_utc_and_allows_midnight_end() -> None:
    scheduled_at = domain.resolve_todo_clock(PLAN_DATE, time(7))
    starts_at, ends_at = interval(time(23), time.min)
    assert scheduled_at.astimezone(domain.TEHRAN).time() == time(7)
    assert starts_at.utcoffset() == timedelta(0)
    assert ends_at.astimezone(domain.TEHRAN).date() == PLAN_DATE + timedelta(days=1)


def test_rejects_non_minute_and_cross_midnight_clocks() -> None:
    with pytest.raises(domain.InvalidStudyPlan, match="whole local minutes"):
        domain.resolve_todo_clock(PLAN_DATE, time(7, 0, 1))
    with pytest.raises(domain.InvalidStudyPlan, match="boundary"):
        interval(time(23), time(1))
    with pytest.raises(domain.InvalidStudyPlan, match="boundary"):
        interval(time.min, time.min)


def test_blocks_allow_gaps_but_reject_overlap_and_wrong_order() -> None:
    first_start, first_end = interval(time(8), time(9))
    second_start, second_end = interval(time(10), time(11))
    first = activity_block(starts_at=first_start, ends_at=first_end)
    second = activity_block(starts_at=second_start, ends_at=second_end)
    domain.StudyPlan.validate_content(PLAN_DATE, (), (first, second))
    overlapping = activity_block(
        starts_at=first_end - timedelta(minutes=1), ends_at=second_end
    )
    with pytest.raises(domain.InvalidStudyPlan, match="overlap"):
        domain.StudyPlan.validate_content(PLAN_DATE, (), (first, overlapping))
    with pytest.raises(domain.InvalidStudyPlan, match="ordered"):
        domain.StudyPlan.validate_content(PLAN_DATE, (), (second, first))


def test_plan_requires_at_least_one_block_or_todo() -> None:
    with pytest.raises(domain.InvalidStudyPlan, match="block or todo"):
        domain.StudyPlan.validate_content(PLAN_DATE, (), ())
    domain.StudyPlan.validate_content(PLAN_DATE, (other_todo(),), ())


def test_fixed_todos_are_optional_unique_and_keep_submission_order() -> None:
    wake = domain.WakeUpTodo(
        todo_id=domain.PlanTodoId(uuid4()),
        scheduled_at=domain.resolve_todo_clock(PLAN_DATE, time(7)),
    )
    other = other_todo()
    sleep = domain.SleepTodo(
        todo_id=domain.PlanTodoId(uuid4()),
        scheduled_at=domain.resolve_todo_clock(PLAN_DATE, time(23)),
    )
    todos: tuple[domain.PlanTodo, ...] = (other, sleep, wake)
    domain.StudyPlan.validate_content(PLAN_DATE, todos, ())
    assert todos == (other, sleep, wake)
    with pytest.raises(domain.InvalidStudyPlan, match="at most once"):
        domain.StudyPlan.validate_content(PLAN_DATE, (wake, wake), ())


def test_timed_todos_must_belong_to_target_date() -> None:
    outside = domain.OtherTodo(
        todo_id=domain.PlanTodoId(uuid4()),
        text="Tomorrow",
        scheduled_at=domain.resolve_todo_clock(PLAN_DATE + timedelta(days=1), time(7)),
    )
    with pytest.raises(domain.InvalidStudyPlan, match="target date"):
        domain.StudyPlan.validate_content(PLAN_DATE, (outside,), ())


def test_other_todo_requires_nonblank_text_and_accepts_optional_time() -> None:
    assert other_todo().scheduled_at is None
    scheduled = domain.OtherTodo(
        todo_id=domain.PlanTodoId(uuid4()),
        text="Dance class",
        scheduled_at=domain.resolve_todo_clock(PLAN_DATE, time(18)),
    )
    assert scheduled.scheduled_at is not None
    with pytest.raises(domain.InvalidStudyPlan, match="text"):
        other_todo(text="   ")


def test_all_block_kinds_accept_non_blank_notes() -> None:
    starts_at, ends_at = interval(time(8), time(9))
    catalog_id = domain.CatalogId(uuid4())
    blocks: tuple[domain.PlanBlock, ...] = (
        activity_block(starts_at=starts_at, ends_at=ends_at, note="Breakfast"),
        study_block(starts_at=starts_at, ends_at=ends_at, note="Chapter one"),
        domain.ReviewBlock(
            block_id=domain.PlanBlockId(uuid4()),
            starts_at=starts_at,
            ends_at=ends_at,
            catalog_id=catalog_id,
            material=domain.StudyMaterial.CLASS_NOTES,
            note="Review mistakes",
        ),
        domain.VideoBlock(
            block_id=domain.PlanBlockId(uuid4()),
            starts_at=starts_at,
            ends_at=ends_at,
            catalog_id=catalog_id,
            note="Watch at 2x",
        ),
        domain.QuestionsBlock(
            block_id=domain.PlanBlockId(uuid4()),
            starts_at=starts_at,
            ends_at=ends_at,
            catalog_id=catalog_id,
            question_type=domain.QuestionType.TEST,
            question_mode=domain.QuestionMode.TIMED,
            question_origin=domain.QuestionOrigin.EXAM_QUESTIONS,
            suggested_question_count=20,
            note="Track timing",
        ),
    )
    assert tuple(block.kind for block in blocks) == tuple(domain.BlockKind)
    with pytest.raises(domain.InvalidStudyPlan, match="note"):
        activity_block(starts_at=starts_at, ends_at=ends_at, note="   ")


def test_material_resources_are_unique_and_supplementary_only() -> None:
    starts_at, ends_at = interval(time(8), time(9))
    resource_id = domain.ResourceId(uuid4())
    block = study_block(
        starts_at=starts_at,
        ends_at=ends_at,
        material=domain.StudyMaterial.SUPPLEMENTARY_BOOK_LESSON,
        resource_ids=(resource_id,),
    )
    assert block.resource_ids == (resource_id,)
    with pytest.raises(domain.InvalidStudyPlan, match="supplementary"):
        study_block(starts_at=starts_at, ends_at=ends_at, resource_ids=(resource_id,))
    with pytest.raises(domain.InvalidStudyPlan, match="unique"):
        study_block(
            starts_at=starts_at,
            ends_at=ends_at,
            material=domain.StudyMaterial.SUPPLEMENTARY_BOOK_LESSON,
            resource_ids=(resource_id, resource_id),
        )


def test_video_accepts_optional_unique_instructors() -> None:
    starts_at, ends_at = interval(time(8), time(9))
    block_id = domain.PlanBlockId(uuid4())
    catalog_id = domain.CatalogId(uuid4())
    assert (
        domain.VideoBlock(
            block_id=block_id,
            starts_at=starts_at,
            ends_at=ends_at,
            catalog_id=catalog_id,
        ).instructor_ids
        == ()
    )
    instructor_id = domain.InstructorId(uuid4())
    with pytest.raises(domain.InvalidStudyPlan, match="unique"):
        domain.VideoBlock(
            block_id=block_id,
            starts_at=starts_at,
            ends_at=ends_at,
            catalog_id=catalog_id,
            instructor_ids=(instructor_id, instructor_id),
        )


@pytest.mark.parametrize(
    ("question_type", "origin"),
    [
        (domain.QuestionType.TEST, domain.QuestionOrigin.SUPPLEMENTARY_BOOK_LESSON),
        (domain.QuestionType.TEST, domain.QuestionOrigin.EXAM_QUESTIONS),
        (domain.QuestionType.DESCRIPTIVE, domain.QuestionOrigin.EXAM_QUESTIONS),
        (
            domain.QuestionType.DESCRIPTIVE,
            domain.QuestionOrigin.SUPPLEMENTARY_BOOK_LESSON,
        ),
    ],
)
def test_accepts_question_type_origin_combinations(
    question_type: domain.QuestionType, origin: domain.QuestionOrigin
) -> None:
    starts_at, ends_at = interval(time(8), time(9))
    block = domain.QuestionsBlock(
        block_id=domain.PlanBlockId(uuid4()),
        starts_at=starts_at,
        ends_at=ends_at,
        catalog_id=domain.CatalogId(uuid4()),
        question_type=question_type,
        question_mode=domain.QuestionMode.PRACTICE,
        question_origin=origin,
    )
    assert block.suggested_question_count is None


def test_rejects_invalid_question_count_and_resources() -> None:
    starts_at, ends_at = interval(time(8), time(9))
    block_id = domain.PlanBlockId(uuid4())
    catalog_id = domain.CatalogId(uuid4())
    with pytest.raises(domain.InvalidStudyPlan, match="positive"):
        domain.QuestionsBlock(
            block_id=block_id,
            starts_at=starts_at,
            ends_at=ends_at,
            catalog_id=catalog_id,
            question_type=domain.QuestionType.TEST,
            question_mode=domain.QuestionMode.EDUCATIONAL,
            question_origin=domain.QuestionOrigin.EXAM_QUESTIONS,
            suggested_question_count=0,
        )
    with pytest.raises(domain.InvalidStudyPlan, match="supplementary"):
        domain.QuestionsBlock(
            block_id=block_id,
            starts_at=starts_at,
            ends_at=ends_at,
            catalog_id=catalog_id,
            question_type=domain.QuestionType.TEST,
            question_mode=domain.QuestionMode.EDUCATIONAL,
            question_origin=domain.QuestionOrigin.EXAM_QUESTIONS,
            resource_ids=(domain.ResourceId(uuid4()),),
        )


def test_self_plan_requires_student_as_creator() -> None:
    with pytest.raises(domain.InvalidStudyPlan):
        domain.StudyPlan(
            plan_id=domain.PlanId(uuid4()),
            student_id=domain.StudentId(uuid4()),
            source=domain.PlanSource.SELF,
            creator_id=domain.CreatorId(uuid4()),
            plan_date=PLAN_DATE,
            todos=(other_todo(),),
            blocks=(),
            created_at=CREATED_AT,
        )


def test_counselor_plan_requires_a_distinct_creator() -> None:
    student_id = domain.StudentId(uuid4())
    with pytest.raises(domain.InvalidStudyPlan, match="differ"):
        domain.StudyPlan(
            plan_id=domain.PlanId(uuid4()),
            student_id=student_id,
            source=domain.PlanSource.COUNSELOR,
            creator_id=domain.CreatorId(student_id),
            plan_date=PLAN_DATE,
            todos=(other_todo(),),
            blocks=(),
            created_at=CREATED_AT,
        )


def test_rehydration_validates_revision_without_recording_creation() -> None:
    aggregate = plan()
    rehydrated = domain.StudyPlan.rehydrate(
        plan_id=aggregate.plan_id,
        student_id=aggregate.student_id,
        source=aggregate.source,
        creator_id=aggregate.creator_id,
        plan_date=aggregate.plan_date,
        todos=aggregate.todos,
        blocks=aggregate.blocks,
        revision=3,
        created_at=aggregate.created_at,
        updated_at=aggregate.updated_at,
    )
    assert rehydrated.revision == 3
    assert rehydrated.events == []

    with pytest.raises(domain.InvalidStudyPlan, match="revision"):
        domain.StudyPlan.rehydrate(
            plan_id=aggregate.plan_id,
            student_id=aggregate.student_id,
            source=aggregate.source,
            creator_id=aggregate.creator_id,
            plan_date=aggregate.plan_date,
            todos=aggregate.todos,
            blocks=aggregate.blocks,
            revision=0,
            created_at=aggregate.created_at,
            updated_at=aggregate.updated_at,
        )


def test_creation_and_changes_are_blocked_at_tehran_midnight() -> None:
    aggregate = plan()
    cutoff = aggregate.cutoff_at
    aggregate.assert_can_be_created(at=cutoff - timedelta(microseconds=1))
    with pytest.raises(domain.StudyPlanModificationNotAllowed):
        aggregate.assert_can_be_created(at=cutoff)
    with pytest.raises(domain.StudyPlanModificationNotAllowed):
        aggregate.mark_deleted(actor_id=aggregate.creator_id, at=cutoff)


def test_revision_replaces_todos_and_blocks_and_records_fact() -> None:
    aggregate = plan()
    aggregate.collect_events()
    starts_at, ends_at = interval(time(14), time(15))
    blocks: tuple[domain.PlanBlock, ...] = (
        study_block(starts_at=starts_at, ends_at=ends_at),
    )
    todos: tuple[domain.PlanTodo, ...] = (other_todo(text="Revised"),)
    aggregate.revise(
        actor_id=aggregate.creator_id,
        expected_revision=1,
        todos=todos,
        blocks=blocks,
        at=CREATED_AT + timedelta(hours=1),
    )
    assert aggregate.revision == 2
    assert aggregate.todos == todos
    assert aggregate.blocks == blocks
    revised_event = aggregate.events[-1]
    assert isinstance(revised_event, domain.StudyPlanRevised)
    assert revised_event.plan_date == PLAN_DATE
    assert len(revised_event.blocks) == 1
    assert revised_event.blocks[0].block_kind is domain.BlockKind.STUDY
    assert revised_event.blocks[0].planned_minutes == 60
    assert revised_event.blocks[0].question_mode is None


def test_lifecycle_events_include_learning_blocks_for_self_and_counselor_plans() -> (
    None
):
    student_id = domain.StudentId(uuid4())
    catalog_id = domain.CatalogId(uuid4())
    act_start, act_end = interval(time(8), time(9))
    study_start, study_end = interval(time(9), time(10, 30))
    q_start, q_end = interval(time(11), time(11, 45))

    study_blk = domain.StudyBlock(
        block_id=domain.PlanBlockId(uuid4()),
        starts_at=study_start,
        ends_at=study_end,
        catalog_id=catalog_id,
        material=domain.StudyMaterial.TEXTBOOK,
    )
    questions_blk = domain.QuestionsBlock(
        block_id=domain.PlanBlockId(uuid4()),
        starts_at=q_start,
        ends_at=q_end,
        catalog_id=catalog_id,
        question_type=domain.QuestionType.TEST,
        question_mode=domain.QuestionMode.TIMED,
        question_origin=domain.QuestionOrigin.EXAM_QUESTIONS,
    )
    self_plan = domain.StudyPlan(
        plan_id=domain.PlanId(uuid4()),
        student_id=student_id,
        source=domain.PlanSource.SELF,
        creator_id=domain.CreatorId(student_id),
        plan_date=PLAN_DATE,
        todos=(),
        blocks=(
            activity_block(starts_at=act_start, ends_at=act_end),
            study_blk,
            questions_blk,
        ),
        created_at=CREATED_AT,
    )

    created_event = self_plan.events[-1]
    assert isinstance(created_event, domain.StudyPlanCreated)
    assert created_event.plan_date == PLAN_DATE
    assert created_event.blocks == (
        domain.PlannedLearningBlockPayload(
            block_id=study_blk.block_id,
            catalog_id=catalog_id,
            block_kind=domain.BlockKind.STUDY,
            planned_minutes=90,
            question_mode=None,
        ),
        domain.PlannedLearningBlockPayload(
            block_id=questions_blk.block_id,
            catalog_id=catalog_id,
            block_kind=domain.BlockKind.QUESTIONS,
            planned_minutes=45,
            question_mode=domain.QuestionMode.TIMED,
        ),
    )

    # Replacement candidate for a SELF plan must also emit StudyPlanRevised with blocks & plan_date
    self_candidate = domain.StudyPlanReplacementCandidate(
        plan_id=self_plan.plan_id,
        student_id=student_id,
        source=domain.PlanSource.SELF,
        creator_id=domain.CreatorId(student_id),
        plan_date=PLAN_DATE,
        revision=1,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )
    self_candidate.revise(
        actor_id=domain.CreatorId(student_id),
        expected_revision=1,
        todos=(),
        blocks=(questions_blk,),
        at=CREATED_AT + timedelta(minutes=30),
    )
    assert len(self_candidate.events) == 1
    self_revised = self_candidate.events[-1]
    assert isinstance(self_revised, domain.StudyPlanRevised)
    assert self_revised.plan_date == PLAN_DATE
    assert self_revised.revision == 2
    assert self_revised.blocks == (
        domain.PlannedLearningBlockPayload(
            block_id=questions_blk.block_id,
            catalog_id=catalog_id,
            block_kind=domain.BlockKind.QUESTIONS,
            planned_minutes=45,
            question_mode=domain.QuestionMode.TIMED,
        ),
    )

    self_plan.collect_events()
    self_plan.mark_deleted(
        actor_id=domain.CreatorId(student_id), at=CREATED_AT + timedelta(hours=1)
    )
    deleted_event = self_plan.events[-1]
    assert isinstance(deleted_event, domain.StudyPlanDeleted)
    assert deleted_event.plan_date == PLAN_DATE


def test_lightweight_replacement_candidate_builds_the_new_aggregate_and_fact() -> None:
    student_id = domain.StudentId(uuid4())
    creator_id = domain.CreatorId(uuid4())
    candidate = domain.StudyPlanReplacementCandidate(
        plan_id=domain.PlanId(uuid4()),
        student_id=student_id,
        source=domain.PlanSource.COUNSELOR,
        creator_id=creator_id,
        plan_date=PLAN_DATE,
        revision=1,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )
    todos: tuple[domain.PlanTodo, ...] = (other_todo(text="Root-only update"),)

    revised = candidate.revise(
        actor_id=candidate.creator_id,
        expected_revision=1,
        todos=todos,
        blocks=(),
        at=CREATED_AT + timedelta(hours=1),
    )

    assert revised.revision == 2
    assert revised.todos == todos
    assert revised.blocks == ()
    assert revised.events == []
    event = candidate.events[-1]
    assert isinstance(event, domain.StudyPlanRevised)
    assert event.revision == 2
    assert event.plan_date == PLAN_DATE
    assert event.blocks == ()


def test_stale_revision_and_non_creator_are_rejected() -> None:
    aggregate = plan()
    with pytest.raises(domain.StudyPlanRevisionConflict):
        aggregate.revise(
            actor_id=aggregate.creator_id,
            expected_revision=2,
            todos=aggregate.todos,
            blocks=aggregate.blocks,
            at=CREATED_AT,
        )
    with pytest.raises(domain.StudyPlanModificationNotAllowed):
        aggregate.mark_deleted(actor_id=domain.CreatorId(uuid4()), at=CREATED_AT)


def test_create_and_delete_record_events() -> None:
    aggregate = plan()
    assert isinstance(aggregate.events[-1], domain.StudyPlanCreated)
    aggregate.collect_events()
    aggregate.mark_deleted(actor_id=aggregate.creator_id, at=CREATED_AT)
    assert isinstance(aggregate.events[-1], domain.StudyPlanDeleted)


def test_lightweight_deletion_candidate_enforces_the_same_policy_and_records_fact() -> (
    None
):
    aggregate = plan()
    candidate = domain.StudyPlanDeletionCandidate(
        plan_id=aggregate.plan_id,
        student_id=aggregate.student_id,
        source=aggregate.source,
        creator_id=aggregate.creator_id,
        plan_date=aggregate.plan_date,
    )

    with pytest.raises(domain.StudyPlanModificationNotAllowed, match="creator"):
        candidate.mark_deleted(
            actor_id=domain.CreatorId(uuid4()),
            at=CREATED_AT,
        )
    with pytest.raises(domain.StudyPlanModificationNotAllowed):
        candidate.mark_deleted(
            actor_id=candidate.creator_id,
            at=candidate.cutoff_at,
        )

    candidate.mark_deleted(actor_id=candidate.creator_id, at=CREATED_AT)
    event = candidate.events[-1]
    assert isinstance(event, domain.StudyPlanDeleted)
    assert event.plan_id == candidate.plan_id
    assert event.student_id == candidate.student_id
    assert event.creator_id == candidate.creator_id
    assert event.plan_date == candidate.plan_date


def test_question_result_validates_counts_reasons_and_derives_correct() -> None:
    zero = domain.QuestionResult(
        block_id=domain.PlanBlockId(uuid4()),
        student_id=domain.StudentId(uuid4()),
        actual_question_count=0,
        wrong_question_count=0,
        unanswered_question_count=0,
        wrong_reason=None,
        unanswered_reason=None,
        wrong_reason_other_note=None,
        unanswered_reason_other_note=None,
        note=None,
        at=CREATED_AT,
    )
    assert zero.correct_question_count == 0
    result = domain.QuestionResult(
        block_id=domain.PlanBlockId(uuid4()),
        student_id=domain.StudentId(uuid4()),
        actual_question_count=70,
        wrong_question_count=10,
        unanswered_question_count=5,
        wrong_reason=domain.QuestionOutcomeReason.CARELESSNESS,
        unanswered_reason=domain.QuestionOutcomeReason.TIME_SHORTAGE,
        wrong_reason_other_note=None,
        unanswered_reason_other_note=None,
        note=None,
        at=CREATED_AT,
    )
    assert result.correct_question_count == 55

    with pytest.raises(domain.InvalidStudyPlanReport, match="exceed"):
        domain.QuestionResult(
            block_id=result.block_id,
            student_id=result.student_id,
            actual_question_count=10,
            wrong_question_count=6,
            unanswered_question_count=5,
            wrong_reason=domain.QuestionOutcomeReason.CARELESSNESS,
            unanswered_reason=domain.QuestionOutcomeReason.TIME_SHORTAGE,
            wrong_reason_other_note=None,
            unanswered_reason_other_note=None,
            note=None,
            at=CREATED_AT,
        )


@pytest.mark.parametrize(
    ("count", "reason"),
    [(0, domain.QuestionOutcomeReason.CARELESSNESS), (1, None)],
)
def test_question_result_requires_reason_exactly_for_positive_count(
    count: int, reason: domain.QuestionOutcomeReason | None
) -> None:
    with pytest.raises(domain.InvalidStudyPlanReport, match="exactly"):
        domain.QuestionResult(
            block_id=domain.PlanBlockId(uuid4()),
            student_id=domain.StudentId(uuid4()),
            actual_question_count=max(count, 1),
            wrong_question_count=count,
            unanswered_question_count=0,
            wrong_reason=reason,
            unanswered_reason=None,
            wrong_reason_other_note=None,
            unanswered_reason_other_note=None,
            note=None,
            at=CREATED_AT,
        )


def test_other_notes_are_conditional_and_general_notes_are_separate() -> None:
    with pytest.raises(domain.InvalidStudyPlanReport, match="only for OTHER"):
        domain.LearningBlockReport(
            block_id=domain.PlanBlockId(uuid4()),
            student_id=domain.StudentId(uuid4()),
            note="general",
            incomplete_reason=domain.LearningIncompleteReason.FATIGUE,
            incomplete_reason_other_note="custom",
            at=CREATED_AT,
        )
    with pytest.raises(domain.InvalidStudyPlanReport, match="required for OTHER"):
        domain.LearningBlockReport(
            block_id=domain.PlanBlockId(uuid4()),
            student_id=domain.StudentId(uuid4()),
            note="general",
            incomplete_reason=domain.LearningIncompleteReason.OTHER,
            incomplete_reason_other_note=None,
            at=CREATED_AT,
        )
    report = domain.LearningBlockReport(
        block_id=domain.PlanBlockId(uuid4()),
        student_id=domain.StudentId(uuid4()),
        note="general",
        incomplete_reason=domain.LearningIncompleteReason.OTHER,
        incomplete_reason_other_note="custom",
        at=CREATED_AT,
    )
    assert report.note == "general"
    assert report.incomplete_reason_other_note == "custom"


def test_daily_and_learning_report_windows_use_tehran_dates() -> None:
    first_midnight = datetime.combine(PLAN_DATE, time.min, domain.TEHRAN).astimezone(
        UTC
    )
    domain.assert_daily_report_window(PLAN_DATE, first_midnight)
    with pytest.raises(domain.StudyPlanReportWindowClosed):
        domain.assert_daily_report_window(PLAN_DATE, first_midnight + timedelta(days=1))
    domain.assert_learning_report_window(
        PLAN_DATE, first_midnight + timedelta(days=1, hours=23)
    )
    with pytest.raises(domain.StudyPlanReportWindowClosed):
        domain.assert_learning_report_window(
            PLAN_DATE, first_midnight + timedelta(days=2)
        )


def test_learning_completion_uses_exact_ninety_percent_integer_rule() -> None:
    assert not domain.learning_block_is_complete(
        completed_seconds=8_999, planned_seconds=10_000
    )
    assert domain.learning_block_is_complete(
        completed_seconds=9_000, planned_seconds=10_000
    )
    with pytest.raises(domain.StudyPlanReportStateConflict, match="after"):
        domain.assert_incomplete_reason_allowed(
            block_ends_at=CREATED_AT + timedelta(hours=1),
            completed_seconds=0,
            planned_seconds=3_600,
            at=CREATED_AT,
        )
    with pytest.raises(domain.StudyPlanReportStateConflict, match="completed"):
        domain.assert_incomplete_reason_allowed(
            block_ends_at=CREATED_AT,
            completed_seconds=3_240,
            planned_seconds=3_600,
            at=CREATED_AT,
        )


def test_block_reporting_requires_ended_block() -> None:
    block_ends_at = CREATED_AT + timedelta(hours=1)
    with pytest.raises(
        domain.StudyPlanReportStateConflict, match="after the block ends"
    ):
        domain.assert_block_ended(block_ends_at=block_ends_at, at=CREATED_AT)

    domain.assert_block_ended(block_ends_at=block_ends_at, at=block_ends_at)
    domain.assert_block_ended(
        block_ends_at=block_ends_at, at=block_ends_at + timedelta(minutes=1)
    )
