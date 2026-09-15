from datetime import UTC, datetime, time
from uuid import uuid4

import pytest

from src.modules.study_planning import domain


def _todo() -> domain.FavoriteTodo:
    return domain.FavoriteTodo(
        todo_id=domain.FavoritePlanTodoId(uuid4()),
        kind=domain.TodoKind.OTHER,
        text="Review notes",
    )


def _block(start: time = time(8), end: time = time(9)) -> domain.FavoriteBlock:
    return domain.FavoriteBlock(
        block_id=domain.FavoritePlanBlockId(uuid4()),
        kind=domain.BlockKind.ACTIVITY,
        start_time=start,
        end_time=end,
        activity_type=domain.ActivityType.OTHER,
    )


def test_favorite_requires_name_and_content() -> None:
    with pytest.raises(domain.InvalidStudyPlan, match="name"):
        domain.FavoriteStudyPlan(
            favorite_plan_id=domain.FavoritePlanId(uuid4()),
            owner_id=domain.CreatorId(uuid4()),
            name="   ",
            todos=(_todo(),),
            blocks=(),
            created_at=datetime.now(UTC),
        )
    with pytest.raises(domain.InvalidStudyPlan, match="block or todo"):
        domain.FavoriteStudyPlan(
            favorite_plan_id=domain.FavoritePlanId(uuid4()),
            owner_id=domain.CreatorId(uuid4()),
            name="Morning",
            todos=(),
            blocks=(),
            created_at=datetime.now(UTC),
        )


def test_favorite_rejects_overlapping_or_unordered_blocks() -> None:
    first = _block()
    second = _block(start=time(8, 30), end=time(10))
    with pytest.raises(domain.InvalidStudyPlan, match="overlap"):
        domain.FavoriteStudyPlan.validate_content((_todo(),), (first, second))
    with pytest.raises(domain.InvalidStudyPlan, match="ordered"):
        domain.FavoriteStudyPlan.validate_content((_todo(),), (second, first))


def test_favorite_accepts_midnight_end_and_rejects_clock_seconds() -> None:
    domain.FavoriteStudyPlan.validate_content(
        (), (_block(start=time(23), end=time.min),)
    )
    with pytest.raises(domain.InvalidStudyPlan, match="whole local minutes"):
        _block(start=time(8, 0, 1))


def test_favorite_question_report_must_follow_one_questions_block() -> None:
    questions_id = domain.FavoritePlanBlockId(uuid4())
    questions = domain.FavoriteBlock(
        block_id=questions_id,
        kind=domain.BlockKind.QUESTIONS,
        start_time=time(8),
        end_time=time(9),
        catalog_id=domain.CatalogId(uuid4()),
        question_type=domain.QuestionType.TEST,
        question_mode=domain.QuestionMode.TIMED,
        question_origin=domain.QuestionOrigin.EXAM_QUESTIONS,
    )
    report = domain.FavoriteBlock(
        block_id=domain.FavoritePlanBlockId(uuid4()),
        kind=domain.BlockKind.QUESTION_REPORT,
        start_time=time(9),
        end_time=time(9, 15),
        questions_block_id=questions_id,
    )
    domain.FavoriteStudyPlan.validate_content((), (questions, report))
    duplicate_report = domain.FavoriteBlock(
        block_id=domain.FavoritePlanBlockId(uuid4()),
        kind=domain.BlockKind.QUESTION_REPORT,
        start_time=time(9, 15),
        end_time=time(9, 30),
        questions_block_id=questions_id,
    )
    with pytest.raises(domain.InvalidStudyPlan, match="duplication"):
        domain.FavoriteStudyPlan.validate_content(
            (), (questions, report, duplicate_report)
        )


def test_favorite_enforces_block_kind_and_resource_semantics() -> None:
    resource_id = domain.ResourceId(uuid4())
    with pytest.raises(domain.InvalidStudyPlan, match="activity"):
        domain.FavoriteBlock(
            block_id=domain.FavoritePlanBlockId(uuid4()),
            kind=domain.BlockKind.ACTIVITY,
            start_time=time(8),
            end_time=time(9),
            activity_type=domain.ActivityType.OTHER,
            material=domain.StudyMaterial.CLASS_NOTES,
        )
    with pytest.raises(domain.InvalidStudyPlan, match="supplementary-book"):
        domain.FavoriteBlock(
            block_id=domain.FavoritePlanBlockId(uuid4()),
            kind=domain.BlockKind.STUDY,
            start_time=time(8),
            end_time=time(9),
            catalog_id=domain.CatalogId(uuid4()),
            material=domain.StudyMaterial.CLASS_NOTES,
            resource_ids=(resource_id,),
        )


def test_favorite_requires_utc_aggregate_timestamps() -> None:
    with pytest.raises(domain.InvalidStudyPlan, match="UTC"):
        domain.FavoriteStudyPlan(
            favorite_plan_id=domain.FavoritePlanId(uuid4()),
            owner_id=domain.CreatorId(uuid4()),
            name="Morning",
            todos=(_todo(),),
            blocks=(),
            created_at=datetime.now(UTC).replace(tzinfo=None),
        )


def test_favorite_owner_revision_and_events() -> None:
    owner = domain.CreatorId(uuid4())
    favorite = domain.FavoriteStudyPlan(
        favorite_plan_id=domain.FavoritePlanId(uuid4()),
        owner_id=owner,
        name="Morning",
        todos=(_todo(),),
        blocks=(),
        created_at=datetime.now(UTC),
    )
    with pytest.raises(domain.StudyPlanModificationNotAllowed):
        favorite.mark_deleted(actor_id=domain.CreatorId(uuid4()), at=datetime.now(UTC))

    favorite.revise(
        actor_id=owner,
        expected_revision=1,
        name="Updated",
        todos=(_todo(),),
        blocks=(),
        at=datetime.now(UTC),
    )
    assert favorite.revision == 2
