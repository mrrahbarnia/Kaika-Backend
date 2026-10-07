from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.modules.learning_directory import domain

NOW = datetime.now(UTC)
pytestmark = pytest.mark.domain


def catalog_item(
    name: str,
    *,
    item_id: domain.CatalogItemId | None = None,
    parent_id: domain.CatalogItemId | None = None,
    item_type: domain.CatalogItemType | None = None,
) -> domain.CatalogManifestItem:
    if item_type is None:
        item_type = (
            domain.CatalogItemType.SUBJECT
            if parent_id is None
            else domain.CatalogItemType.CHAPTER
        )
    return domain.CatalogManifestItem(
        item_id=item_id or domain.CatalogItemId(uuid4()),
        parent_id=parent_id,
        name=name,
        item_type=item_type,
    )


def instructor_item(
    name: str,
    *,
    catalog_ids: tuple[domain.CatalogItemId, ...],
    instructor_id: domain.InstructorId | None = None,
) -> domain.InstructorManifestItem:
    return domain.InstructorManifestItem(
        instructor_id=instructor_id or domain.InstructorId(uuid4()),
        name=name,
        catalog_ids=catalog_ids,
    )


def resource_item(
    name: str, *, resource_id: domain.ResourceId | None = None
) -> domain.ResourceManifestItem:
    return domain.ResourceManifestItem(
        resource_id=resource_id or domain.ResourceId(uuid4()), name=name
    )


def academic_manifest() -> domain.AcademicStructureManifest:
    stages: tuple[domain.EducationStageManifestItem, ...] = tuple(
        domain.EducationStageManifestItem(
            stage_id=domain.EducationStageId(uuid4()),
            code=code,
            name=code.value,
            position=position,
        )
        for position, code in enumerate(domain.EducationStageCode)
    )
    grades: tuple[domain.GradeManifestItem, ...] = tuple(
        domain.GradeManifestItem(
            grade_id=domain.GradeId(uuid4()),
            stage_id=stages[0 if ordinal <= 6 else 1 if ordinal <= 9 else 2].stage_id,
            code=f"grade_{ordinal}",
            name=f"grade {ordinal}",
            ordinal=ordinal,
            position=ordinal - 1,
        )
        for ordinal in range(1, 13)
    )
    tracks: tuple[domain.AcademicTrackManifestItem, ...] = tuple(
        domain.AcademicTrackManifestItem(
            track_id=domain.AcademicTrackId(uuid4()),
            code=code,
            name=code.value,
            position=position,
        )
        for position, code in enumerate(domain.AcademicTrackCode)
    )
    curricula: tuple[domain.CurriculumManifestItem, ...] = tuple(
        domain.CurriculumManifestItem(
            curriculum_id=domain.CurriculumId(uuid4()),
            grade_id=grade.grade_id,
            track_id=track.track_id if track is not None else None,
            catalog_ids=(),
        )
        for grade in grades
        for track in (tracks if grade.ordinal >= 10 else (None,))
    )
    return domain.AcademicStructureManifest(
        revision=1,
        stages=stages,
        grades=grades,
        tracks=tracks,
        curricula=curricula,
    )


def test_catalog_manifest_accepts_an_arbitrary_depth_tree() -> None:
    root = catalog_item("root", item_type=domain.CatalogItemType.SUBJECT)
    course = catalog_item(
        "course", parent_id=root.item_id, item_type=domain.CatalogItemType.COURSE
    )
    section = catalog_item(
        "section", parent_id=course.item_id, item_type=domain.CatalogItemType.SECTION
    )
    leaf = catalog_item(
        "leaf", parent_id=section.item_id, item_type=domain.CatalogItemType.SUBTOPIC
    )

    assert domain.validate_catalog_manifest((root, course, section, leaf)) == (
        root,
        course,
        section,
        leaf,
    )


def test_catalog_manifest_accepts_math_and_biology_curriculum_hierarchies() -> None:
    # Math: SUBJECT -> COURSE -> SECTION -> SUBTOPIC
    math_root = catalog_item("ریاضی", item_type=domain.CatalogItemType.SUBJECT)
    math_course = catalog_item(
        "ریاضی یازدهم",
        parent_id=math_root.item_id,
        item_type=domain.CatalogItemType.COURSE,
    )
    math_section = catalog_item(
        "مشتق",
        parent_id=math_course.item_id,
        item_type=domain.CatalogItemType.SECTION,
    )
    math_subtopic = catalog_item(
        "تعریف مشتق",
        parent_id=math_section.item_id,
        item_type=domain.CatalogItemType.SUBTOPIC,
    )

    # Biology: SUBJECT -> COURSE -> CHAPTER -> DISCOURSE -> SUBTOPIC
    bio_root = catalog_item("زیست‌شناسی", item_type=domain.CatalogItemType.SUBJECT)
    bio_course = catalog_item(
        "زیست دهم",
        parent_id=bio_root.item_id,
        item_type=domain.CatalogItemType.COURSE,
    )
    bio_chapter = catalog_item(
        "تنظیم عصبی",
        parent_id=bio_course.item_id,
        item_type=domain.CatalogItemType.CHAPTER,
    )
    bio_discourse = catalog_item(
        "گفتار ۱",
        parent_id=bio_chapter.item_id,
        item_type=domain.CatalogItemType.DISCOURSE,
    )
    bio_subtopic = catalog_item(
        "یاخته‌های عصبی",
        parent_id=bio_discourse.item_id,
        item_type=domain.CatalogItemType.SUBTOPIC,
    )

    # Direct: SUBJECT -> CHAPTER -> DISCOURSE -> SUBTOPIC
    direct_root = catalog_item("علوم", item_type=domain.CatalogItemType.SUBJECT)
    direct_chapter = catalog_item(
        "فصل اول",
        parent_id=direct_root.item_id,
        item_type=domain.CatalogItemType.CHAPTER,
    )
    direct_discourse = catalog_item(
        "گفتار اول",
        parent_id=direct_chapter.item_id,
        item_type=domain.CatalogItemType.DISCOURSE,
    )
    direct_subtopic = catalog_item(
        "زیرمبحث اول",
        parent_id=direct_discourse.item_id,
        item_type=domain.CatalogItemType.SUBTOPIC,
    )

    items = (
        math_root,
        math_course,
        math_section,
        math_subtopic,
        bio_root,
        bio_course,
        bio_chapter,
        bio_discourse,
        bio_subtopic,
        direct_root,
        direct_chapter,
        direct_discourse,
        direct_subtopic,
    )
    assert domain.validate_catalog_manifest(items) == items


def test_catalog_manifest_rejects_subject_with_parent() -> None:
    root = catalog_item("root", item_type=domain.CatalogItemType.SUBJECT)
    invalid_subject = catalog_item(
        "child_subject",
        parent_id=root.item_id,
        item_type=domain.CatalogItemType.SUBJECT,
    )
    with pytest.raises(domain.InvalidCatalogManifest, match="cannot have a parent"):
        domain.validate_catalog_manifest((root, invalid_subject))


@pytest.mark.parametrize(
    "item_type",
    [
        domain.CatalogItemType.COURSE,
        domain.CatalogItemType.CHAPTER,
        domain.CatalogItemType.SECTION,
        domain.CatalogItemType.DISCOURSE,
        domain.CatalogItemType.SUBTOPIC,
    ],
)
def test_catalog_manifest_rejects_non_subject_without_parent(
    item_type: domain.CatalogItemType,
) -> None:
    item = catalog_item("orphan_type", parent_id=None, item_type=item_type)
    with pytest.raises(domain.InvalidCatalogManifest, match="must have a parent"):
        domain.validate_catalog_manifest((item,))


@pytest.mark.parametrize(
    ("parent_type", "child_type"),
    [
        (domain.CatalogItemType.SUBJECT, domain.CatalogItemType.DISCOURSE),
        (domain.CatalogItemType.SUBJECT, domain.CatalogItemType.SUBTOPIC),
        (domain.CatalogItemType.COURSE, domain.CatalogItemType.DISCOURSE),
        (domain.CatalogItemType.CHAPTER, domain.CatalogItemType.COURSE),
        (domain.CatalogItemType.SECTION, domain.CatalogItemType.COURSE),
        (domain.CatalogItemType.DISCOURSE, domain.CatalogItemType.COURSE),
        (domain.CatalogItemType.DISCOURSE, domain.CatalogItemType.SECTION),
        (domain.CatalogItemType.SUBTOPIC, domain.CatalogItemType.COURSE),
        (domain.CatalogItemType.SUBTOPIC, domain.CatalogItemType.CHAPTER),
    ],
)
def test_catalog_manifest_rejects_invalid_parent_type_transitions(
    parent_type: domain.CatalogItemType,
    child_type: domain.CatalogItemType,
) -> None:
    root = catalog_item("root", item_type=domain.CatalogItemType.SUBJECT)
    items: tuple[domain.CatalogManifestItem, ...]
    if parent_type is domain.CatalogItemType.SUBJECT:
        parent = root
        child = catalog_item(
            "child", parent_id=parent.item_id, item_type=child_type
        )
        items = (root, child)
    else:
        chain: list[domain.CatalogManifestItem] = [root]
        course = catalog_item(
            "course", parent_id=root.item_id, item_type=domain.CatalogItemType.COURSE
        )
        chain.append(course)
        if parent_type is domain.CatalogItemType.COURSE:
            parent = course
        elif parent_type in (
            domain.CatalogItemType.CHAPTER,
            domain.CatalogItemType.DISCOURSE,
        ):
            chapter = catalog_item(
                "chapter", parent_id=course.item_id, item_type=domain.CatalogItemType.CHAPTER
            )
            chain.append(chapter)
            if parent_type is domain.CatalogItemType.CHAPTER:
                parent = chapter
            else:
                discourse = catalog_item(
                    "discourse",
                    parent_id=chapter.item_id,
                    item_type=domain.CatalogItemType.DISCOURSE,
                )
                chain.append(discourse)
                parent = discourse
        elif parent_type is domain.CatalogItemType.SECTION:
            section = catalog_item(
                "section", parent_id=course.item_id, item_type=domain.CatalogItemType.SECTION
            )
            chain.append(section)
            parent = section
        else:
            section = catalog_item(
                "section", parent_id=course.item_id, item_type=domain.CatalogItemType.SECTION
            )
            chain.append(section)
            subtopic = catalog_item(
                "subtopic", parent_id=section.item_id, item_type=domain.CatalogItemType.SUBTOPIC
            )
            chain.append(subtopic)
            parent = subtopic

        child = catalog_item(
            "child", parent_id=parent.item_id, item_type=child_type
        )
        items = (*chain, child)

    with pytest.raises(domain.InvalidCatalogManifest, match="cannot have a parent"):
        domain.validate_catalog_manifest(items)


def test_catalog_manifest_rejects_duplicate_missing_parent_and_cycle() -> None:
    root = catalog_item("root")
    duplicate = catalog_item("duplicate", item_id=root.item_id)
    with pytest.raises(domain.InvalidCatalogManifest, match="unique"):
        domain.validate_catalog_manifest((root, duplicate))

    with pytest.raises(domain.InvalidCatalogManifest, match="missing"):
        domain.validate_catalog_manifest(
            (
                catalog_item(
                    "orphan",
                    parent_id=domain.CatalogItemId(uuid4()),
                    item_type=domain.CatalogItemType.COURSE,
                ),
            )
        )

    first_id = domain.CatalogItemId(uuid4())
    second_id = domain.CatalogItemId(uuid4())
    with pytest.raises(domain.InvalidCatalogManifest, match="cycle"):
        domain.validate_catalog_manifest(
            (
                catalog_item(
                    "first",
                    item_id=first_id,
                    parent_id=second_id,
                    item_type=domain.CatalogItemType.COURSE,
                ),
                catalog_item(
                    "second",
                    item_id=second_id,
                    parent_id=first_id,
                    item_type=domain.CatalogItemType.COURSE,
                ),
            )
        )


def test_all_manifests_reject_blank_and_oversized_names() -> None:
    catalog = catalog_item("catalog")
    with pytest.raises(domain.InvalidCatalogManifest, match="empty"):
        domain.validate_catalog_manifest((catalog_item("  "),))
    with pytest.raises(domain.InvalidInstructorManifest, match="255"):
        domain.validate_instructor_manifest(
            (instructor_item("x" * 256, catalog_ids=(catalog.item_id,)),),
            catalog_items=(catalog,),
        )
    with pytest.raises(domain.InvalidResourceManifest, match="empty"):
        domain.validate_resource_manifest((resource_item("  "),))


def test_instructor_manifest_accepts_multiple_catalog_items() -> None:
    mathematics = catalog_item("mathematics")
    derivative = catalog_item("derivative", parent_id=mathematics.item_id)
    instructor = instructor_item(
        "John Doe", catalog_ids=(mathematics.item_id, derivative.item_id)
    )

    assert domain.validate_instructor_manifest(
        (instructor,), catalog_items=(mathematics, derivative)
    ) == (instructor,)


def test_academic_manifest_contains_eighteen_valid_curricula() -> None:
    manifest = academic_manifest()
    manifest = domain.validate_academic_structure_manifest(
        manifest,
        catalog_items=(),
    )
    assert len(manifest.stages) == 3
    assert len(manifest.grades) == 12
    assert len(manifest.tracks) == 3
    assert len(manifest.curricula) == 18


def test_curriculum_catalog_relevance_includes_ancestors_and_descendants() -> None:
    subject = catalog_item("subject", item_type=domain.CatalogItemType.SUBJECT)
    course = catalog_item(
        "course", parent_id=subject.item_id, item_type=domain.CatalogItemType.COURSE
    )
    section = catalog_item(
        "section", parent_id=course.item_id, item_type=domain.CatalogItemType.SECTION
    )
    subtopic = catalog_item(
        "subtopic",
        parent_id=section.item_id,
        item_type=domain.CatalogItemType.SUBTOPIC,
    )
    nodes = tuple(
        domain.CurriculumCatalogNode(
            item_id=item.item_id,
            parent_id=item.parent_id,
        )
        for item in (subject, course, section, subtopic)
    )

    assert domain.resolve_curriculum_catalog_ids(
        nodes, frozenset({course.item_id})
    ) == frozenset(
        {subject.item_id, course.item_id, section.item_id, subtopic.item_id}
    )


def test_academic_manifest_rejects_duplicate_curriculum_combination() -> None:
    valid = academic_manifest()
    duplicate = replace(
        valid.curricula[0],
        curriculum_id=domain.CurriculumId(uuid4()),
    )
    manifest = replace(
        valid,
        curricula=(*valid.curricula, duplicate),
    )
    with pytest.raises(domain.InvalidCurriculumManifest, match="combinations"):
        domain.validate_academic_structure_manifest(
            manifest, catalog_items=()
        )


def test_upper_secondary_curriculum_requires_track() -> None:
    valid = academic_manifest()
    upper_grade = next(grade for grade in valid.grades if grade.ordinal == 10)
    curriculum = next(
        item
        for item in valid.curricula
        if item.grade_id == upper_grade.grade_id
    )
    invalid = replace(curriculum, track_id=None)
    manifest = replace(
        valid,
        curricula=(invalid,),
    )
    with pytest.raises(domain.InvalidCurriculumManifest, match="require"):
        domain.validate_academic_structure_manifest(
            manifest, catalog_items=()
        )


def test_non_upper_secondary_curriculum_rejects_track() -> None:
    valid = academic_manifest()
    lower_grade = next(grade for grade in valid.grades if grade.ordinal == 8)
    curriculum = next(
        item
        for item in valid.curricula
        if item.grade_id == lower_grade.grade_id
    )
    invalid = replace(
        curriculum,
        track_id=valid.tracks[0].track_id,
    )
    manifest = replace(
        valid,
        curricula=(invalid,),
    )
    with pytest.raises(domain.InvalidCurriculumManifest, match="require"):
        domain.validate_academic_structure_manifest(
            manifest, catalog_items=()
        )


def test_curriculum_catalog_reference_must_exist() -> None:
    valid = academic_manifest()
    curriculum = replace(
        valid.curricula[0],
        catalog_ids=(domain.CatalogItemId(uuid4()),),
    )
    manifest = replace(valid, curricula=(curriculum,))
    with pytest.raises(domain.InvalidCurriculumManifest, match="catalog item"):
        domain.validate_academic_structure_manifest(
            manifest, catalog_items=()
        )


def test_instructor_manifest_rejects_invalid_ids_and_assignments() -> None:
    catalog = catalog_item("catalog")
    duplicate_id = domain.InstructorId(uuid4())
    duplicate = (
        instructor_item(
            "first", instructor_id=duplicate_id, catalog_ids=(catalog.item_id,)
        ),
        instructor_item(
            "second", instructor_id=duplicate_id, catalog_ids=(catalog.item_id,)
        ),
    )
    with pytest.raises(domain.InvalidInstructorManifest, match="IDs must be unique"):
        domain.validate_instructor_manifest(duplicate, catalog_items=(catalog,))

    with pytest.raises(domain.InvalidInstructorManifest, match="at least one"):
        domain.validate_instructor_manifest(
            (instructor_item("none", catalog_ids=()),), catalog_items=(catalog,)
        )

    with pytest.raises(domain.InvalidInstructorManifest, match="must be unique"):
        domain.validate_instructor_manifest(
            (
                instructor_item(
                    "duplicate catalogs",
                    catalog_ids=(catalog.item_id, catalog.item_id),
                ),
            ),
            catalog_items=(catalog,),
        )

    with pytest.raises(domain.InvalidInstructorManifest, match="must exist"):
        domain.validate_instructor_manifest(
            (
                instructor_item(
                    "missing catalog",
                    catalog_ids=(domain.CatalogItemId(uuid4()),),
                ),
            ),
            catalog_items=(catalog,),
        )


def test_resource_manifest_rejects_duplicate_ids() -> None:
    resource_id = domain.ResourceId(uuid4())
    with pytest.raises(domain.InvalidResourceManifest, match="unique"):
        domain.validate_resource_manifest(
            (
                resource_item("first", resource_id=resource_id),
                resource_item("second", resource_id=resource_id),
            )
        )


# @pytest.mark.parametrize(
#     ("revision", "event_type"),
#     [
#         (domain.CatalogRevision(version=4), domain.CatalogItemsReconciled),
#         (domain.InstructorRevision(version=4), domain.InstructorsReconciled),
#         (domain.ResourceRevision(version=4), domain.ResourcesReconciled),
#     ],
# )
# def test_dataset_revisions_increment_independently_and_record_facts(
#     revision: domain.CatalogRevision
#     | domain.InstructorRevision
#     | domain.ResourceRevision,
#     event_type: type[
#         domain.CatalogItemsReconciled
#         | domain.InstructorsReconciled
#         | domain.ResourcesReconciled
#     ],
# ) -> None:
#     assert not revision.record_reconciliation(
#         inserted_count=0,
#         updated_count=0,
#         restored_count=0,
#         deleted_count=0,
#         at=NOW,
#     )
#     assert revision.version == 4
#     assert revision.events == []
#
#     assert revision.record_reconciliation(
#         inserted_count=2,
#         updated_count=1,
#         restored_count=0,
#         deleted_count=3,
#         at=NOW,
#     )
#     assert revision.version == 5
#     event = revision.events[0]
#     assert isinstance(event, event_type)
#     assert event.version == 5
#     assert event.inserted_count == 2
#     assert event.deleted_count == 3
