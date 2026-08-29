from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4

import pytest

from src.modules.study_planning import domain

CREATED_AT = datetime(2026, 8, 27, 8, tzinfo=UTC)
PLAN_DATE = date(2026, 8, 29)


def activity_block(
    *,
    starts_at: datetime,
    ends_at: datetime,
    activity_type: domain.ActivityType = domain.ActivityType.REST,
) -> domain.PlanBlock:
    return domain.ActivityBlock(
        block_id=domain.PlanBlockId(uuid4()),
        starts_at=starts_at,
        ends_at=ends_at,
        activity_type=activity_type,
    )


def study_block(
    *,
    starts_at: datetime,
    ends_at: datetime,
    method: domain.StudyMethod = domain.StudyMethod.STUDY,
    material: domain.StudyMaterial | None = domain.StudyMaterial.TEXTBOOK,
    question_type: domain.QuestionType | None = None,
) -> domain.PlanBlock:
    return domain.StudyBlock(
        block_id=domain.PlanBlockId(uuid4()),
        starts_at=starts_at,
        ends_at=ends_at,
        catalog_id=domain.CatalogId(uuid4()),
        study_method=method,
        study_material=material,
        question_type=question_type,
    )


def plan() -> domain.StudyPlan:
    student_id = domain.StudentId(uuid4())
    wake_at, sleep_at = domain.resolve_schedule_window(
        PLAN_DATE, time(7), time(23)
    )
    return domain.StudyPlan(
        plan_id=domain.PlanId(uuid4()),
        student_id=student_id,
        source=domain.PlanSource.SELF,
        creator_id=domain.CreatorId(student_id),
        plan_date=PLAN_DATE,
        wake_at=wake_at,
        sleep_at=sleep_at,
        blocks=(activity_block(starts_at=wake_at, ends_at=sleep_at),),
        created_at=CREATED_AT,
    )


def test_resolves_overnight_tehran_schedule_to_utc() -> None:
    wake_at, sleep_at = domain.resolve_schedule_window(
        PLAN_DATE, time(22), time(6)
    )

    assert sleep_at - wake_at == timedelta(hours=8)
    assert wake_at.utcoffset() == timedelta(0)
    assert sleep_at.astimezone(domain.TEHRAN).date() == PLAN_DATE + timedelta(days=1)


def test_rejects_equal_or_non_minute_clock_values() -> None:
    with pytest.raises(domain.InvalidStudyPlan):
        domain.resolve_schedule_window(PLAN_DATE, time(7), time(7))
    with pytest.raises(domain.InvalidStudyPlan):
        domain.resolve_schedule_window(PLAN_DATE, time(7, 0, 1), time(23))


def test_schedule_requires_exact_contiguous_coverage() -> None:
    wake_at, sleep_at = domain.resolve_schedule_window(
        PLAN_DATE, time(7), time(23)
    )
    first_end = wake_at + timedelta(hours=3)
    with pytest.raises(domain.InvalidStudyPlan, match="contiguous"):
        domain.StudyPlan(
            plan_id=domain.PlanId(uuid4()),
            student_id=domain.StudentId(uuid4()),
            source=domain.PlanSource.COUNSELOR,
            creator_id=domain.CreatorId(uuid4()),
            plan_date=PLAN_DATE,
            wake_at=wake_at,
            sleep_at=sleep_at,
            blocks=(
                activity_block(starts_at=wake_at, ends_at=first_end),
                activity_block(
                    starts_at=first_end + timedelta(minutes=1), ends_at=sleep_at
                ),
            ),
            created_at=CREATED_AT,
        )


@pytest.mark.parametrize(
    ("method", "material", "question_type"),
    [
        (domain.StudyMethod.STUDY, None, None),
        (
            domain.StudyMethod.QUESTIONS,
            domain.StudyMaterial.TEXTBOOK,
            domain.QuestionType.MULTIPLE_CHOICE,
        ),
        (domain.StudyMethod.VIDEO, None, domain.QuestionType.DESCRIPTIVE),
    ],
)
def test_rejects_invalid_study_taxonomy(
    method: domain.StudyMethod,
    material: domain.StudyMaterial | None,
    question_type: domain.QuestionType | None,
) -> None:
    with pytest.raises(domain.InvalidStudyPlan):
        study_block(
            starts_at=CREATED_AT,
            ends_at=CREATED_AT + timedelta(hours=1),
            method=method,
            material=material,
            question_type=question_type,
        )


def test_question_block_requires_and_accepts_question_type() -> None:
    block = study_block(
        starts_at=CREATED_AT,
        ends_at=CREATED_AT + timedelta(hours=1),
        method=domain.StudyMethod.QUESTIONS,
        material=None,
        question_type=domain.QuestionType.DESCRIPTIVE,
    )
    assert block.question_type is domain.QuestionType.DESCRIPTIVE


@pytest.mark.parametrize(
    ("method", "material", "question_type"),
    [
        (domain.StudyMethod.STUDY, domain.StudyMaterial.TEXTBOOK, None),
        (domain.StudyMethod.REVIEW, domain.StudyMaterial.CLASS_NOTES, None),
        (domain.StudyMethod.VIDEO, None, None),
        (
            domain.StudyMethod.QUESTIONS,
            None,
            domain.QuestionType.MULTIPLE_CHOICE,
        ),
    ],
)
def test_accepts_each_study_taxonomy(
    method: domain.StudyMethod,
    material: domain.StudyMaterial | None,
    question_type: domain.QuestionType | None,
) -> None:
    block = study_block(
        starts_at=CREATED_AT,
        ends_at=CREATED_AT + timedelta(hours=1),
        method=method,
        material=material,
        question_type=question_type,
    )

    assert block.kind is domain.BlockKind.STUDY


def test_activity_and_study_blocks_have_derived_kinds() -> None:
    activity = activity_block(
        starts_at=CREATED_AT,
        ends_at=CREATED_AT + timedelta(hours=1),
    )
    study = study_block(
        starts_at=CREATED_AT,
        ends_at=CREATED_AT + timedelta(hours=1),
    )

    assert activity.kind is domain.BlockKind.ACTIVITY
    assert study.kind is domain.BlockKind.STUDY


def test_self_plan_requires_student_as_creator() -> None:
    wake_at, sleep_at = domain.resolve_schedule_window(
        PLAN_DATE, time(7), time(23)
    )
    with pytest.raises(domain.InvalidStudyPlan):
        domain.StudyPlan(
            plan_id=domain.PlanId(uuid4()),
            student_id=domain.StudentId(uuid4()),
            source=domain.PlanSource.SELF,
            creator_id=domain.CreatorId(uuid4()),
            plan_date=PLAN_DATE,
            wake_at=wake_at,
            sleep_at=sleep_at,
            blocks=(activity_block(starts_at=wake_at, ends_at=sleep_at),),
            created_at=CREATED_AT,
        )


def test_creation_and_changes_are_blocked_at_tehran_midnight() -> None:
    aggregate = plan()
    cutoff = aggregate.cutoff_at

    aggregate.assert_can_be_created(at=cutoff - timedelta(microseconds=1))
    with pytest.raises(domain.StudyPlanModificationNotAllowed):
        aggregate.assert_can_be_created(at=cutoff)
    with pytest.raises(domain.StudyPlanModificationNotAllowed):
        aggregate.mark_deleted(actor_id=aggregate.creator_id, at=cutoff)


def test_revision_replaces_blocks_and_records_fact() -> None:
    aggregate = plan()
    aggregate.collect_events()
    midpoint = aggregate.wake_at + timedelta(hours=2)
    blocks = (
        study_block(starts_at=aggregate.wake_at, ends_at=midpoint),
        activity_block(starts_at=midpoint, ends_at=aggregate.sleep_at),
    )

    aggregate.revise(
        actor_id=aggregate.creator_id,
        expected_revision=1,
        wake_at=aggregate.wake_at,
        sleep_at=aggregate.sleep_at,
        blocks=blocks,
        at=CREATED_AT + timedelta(hours=1),
    )

    assert aggregate.revision == 2
    assert aggregate.blocks == blocks
    assert isinstance(aggregate.events[-1], domain.StudyPlanRevised)


def test_stale_revision_and_non_creator_are_rejected() -> None:
    aggregate = plan()
    with pytest.raises(domain.StudyPlanRevisionConflict):
        aggregate.revise(
            actor_id=aggregate.creator_id,
            expected_revision=2,
            wake_at=aggregate.wake_at,
            sleep_at=aggregate.sleep_at,
            blocks=aggregate.blocks,
            at=CREATED_AT,
        )
    with pytest.raises(domain.StudyPlanModificationNotAllowed):
        aggregate.mark_deleted(
            actor_id=domain.CreatorId(uuid4()),
            at=CREATED_AT,
        )


def test_create_and_delete_record_events() -> None:
    aggregate = plan()
    assert isinstance(aggregate.events[-1], domain.StudyPlanCreated)
    aggregate.collect_events()

    aggregate.mark_deleted(actor_id=aggregate.creator_id, at=CREATED_AT)

    assert isinstance(aggregate.events[-1], domain.StudyPlanDeleted)
