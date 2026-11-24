from collections.abc import Callable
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
    stage_code: domain.EducationStageCode = domain.EducationStageCode.UPPER_SECONDARY
    stages: tuple[domain.EducationStageManifestItem, ...] = (
        domain.EducationStageManifestItem(
            stage_id=domain.EducationStageId(uuid4()),
            code=stage_code,
            name=stage_code.value,
            position=0,
        ),
    )
    grades: tuple[domain.GradeManifestItem, ...] = tuple(
        domain.GradeManifestItem(
            grade_id=domain.GradeId(uuid4()),
            stage_id=stages[0].stage_id,
            code=f"grade_{ordinal}",
            name=f"grade {ordinal}",
            ordinal=ordinal,
            position=ordinal - 10,
        )
        for ordinal in (10, 11, 12)
    )
    track_codes: tuple[domain.AcademicTrackCode, ...] = (
        domain.AcademicTrackCode.MATHEMATICS,
        domain.AcademicTrackCode.EXPERIMENTAL_SCIENCES,
        domain.AcademicTrackCode.HUMANITIES,
    )
    tracks: tuple[domain.AcademicTrackManifestItem, ...] = tuple(
        domain.AcademicTrackManifestItem(
            track_id=domain.AcademicTrackId(uuid4()),
            code=track_code,
            name=track_code.value,
            position=position,
        )
        for position, track_code in enumerate(track_codes)
    )
    curricula: tuple[domain.CurriculumManifestItem, ...] = tuple(
        domain.CurriculumManifestItem(
            curriculum_id=domain.CurriculumId(uuid4()),
            grade_id=grade.grade_id,
            track_id=track.track_id,
            catalog_ids=(),
        )
        for grade in grades
        for track in tracks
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
    chapter = catalog_item(
        "chapter", parent_id=course.item_id, item_type=domain.CatalogItemType.CHAPTER
    )
    section = catalog_item(
        "section", parent_id=chapter.item_id, item_type=domain.CatalogItemType.SECTION
    )

    assert domain.validate_catalog_manifest((root, course, chapter, section)) == (
        root,
        course,
        chapter,
        section,
    )


def test_catalog_manifest_accepts_math_and_biology_curriculum_hierarchies() -> None:
    # Math: SUBJECT -> COURSE -> CHAPTER -> SECTION
    math_root = catalog_item("ریاضی", item_type=domain.CatalogItemType.SUBJECT)
    math_course = catalog_item(
        "ریاضی یازدهم",
        parent_id=math_root.item_id,
        item_type=domain.CatalogItemType.COURSE,
    )
    math_chapter = catalog_item(
        "مشتق",
        parent_id=math_course.item_id,
        item_type=domain.CatalogItemType.CHAPTER,
    )
    math_section = catalog_item(
        "تعریف مشتق",
        parent_id=math_chapter.item_id,
        item_type=domain.CatalogItemType.SECTION,
    )

    # Biology: SUBJECT -> COURSE -> CHAPTER -> SECTION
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
    bio_section = catalog_item(
        "یاخته‌های عصبی",
        parent_id=bio_chapter.item_id,
        item_type=domain.CatalogItemType.SECTION,
    )

    items = (
        math_root,
        math_course,
        math_chapter,
        math_section,
        bio_root,
        bio_course,
        bio_chapter,
        bio_section,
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
        (domain.CatalogItemType.SUBJECT, domain.CatalogItemType.CHAPTER),
        (domain.CatalogItemType.SUBJECT, domain.CatalogItemType.SECTION),
        (domain.CatalogItemType.COURSE, domain.CatalogItemType.SECTION),
        (domain.CatalogItemType.CHAPTER, domain.CatalogItemType.COURSE),
        (domain.CatalogItemType.SECTION, domain.CatalogItemType.COURSE),
        (domain.CatalogItemType.SECTION, domain.CatalogItemType.CHAPTER),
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
        child = catalog_item("child", parent_id=parent.item_id, item_type=child_type)
        items = (root, child)
    else:
        chain: list[domain.CatalogManifestItem] = [root]
        course = catalog_item(
            "course", parent_id=root.item_id, item_type=domain.CatalogItemType.COURSE
        )
        chain.append(course)
        if parent_type is domain.CatalogItemType.COURSE:
            parent = course
        elif parent_type is domain.CatalogItemType.CHAPTER:
            chapter = catalog_item(
                "chapter",
                parent_id=course.item_id,
                item_type=domain.CatalogItemType.CHAPTER,
            )
            chain.append(chapter)
            parent = chapter
        else:
            chapter = catalog_item(
                "chapter",
                parent_id=course.item_id,
                item_type=domain.CatalogItemType.CHAPTER,
            )
            chain.append(chapter)
            section = catalog_item(
                "section",
                parent_id=chapter.item_id,
                item_type=domain.CatalogItemType.SECTION,
            )
            chain.append(section)
            parent = section

        child = catalog_item("child", parent_id=parent.item_id, item_type=child_type)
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


def test_academic_manifest_contains_nine_valid_curricula() -> None:
    manifest = academic_manifest()
    manifest = domain.validate_academic_structure_manifest(
        manifest,
        catalog_items=(),
    )
    assert len(manifest.stages) == 1
    assert len(manifest.grades) == 3
    assert len(manifest.tracks) == 3
    assert len(manifest.curricula) == 9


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
        domain.validate_academic_structure_manifest(manifest, catalog_items=())


def test_upper_secondary_curriculum_requires_track() -> None:
    valid = academic_manifest()
    upper_grade = next(grade for grade in valid.grades if grade.ordinal == 10)
    curriculum = next(
        item for item in valid.curricula if item.grade_id == upper_grade.grade_id
    )
    invalid = replace(curriculum, track_id=None)
    manifest = replace(
        valid,
        curricula=(invalid,),
    )
    with pytest.raises(domain.InvalidCurriculumManifest, match="require"):
        domain.validate_academic_structure_manifest(manifest, catalog_items=())


def test_invalid_grade_ordinal_rejected() -> None:
    valid = academic_manifest()
    invalid_grade = replace(valid.grades[0], ordinal=9)
    manifest = replace(
        valid,
        grades=(invalid_grade, valid.grades[1], valid.grades[2]),
    )
    with pytest.raises(
        domain.InvalidCurriculumManifest, match="grade stage boundaries are invalid"
    ):
        domain.validate_academic_structure_manifest(manifest, catalog_items=())


def test_curriculum_catalog_reference_must_exist() -> None:
    valid = academic_manifest()
    curriculum = replace(
        valid.curricula[0],
        catalog_ids=(domain.CatalogItemId(uuid4()),),
    )
    manifest = replace(valid, curricula=(curriculum,))
    with pytest.raises(domain.InvalidCurriculumManifest, match="catalog item"):
        domain.validate_academic_structure_manifest(manifest, catalog_items=())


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


@pytest.mark.parametrize(
    "revision_factory",
    [
        lambda: domain.CatalogRevision(version=4),
        lambda: domain.InstructorRevision(version=4),
        lambda: domain.ResourceRevision(version=4),
        lambda: domain.AcademicStructureRevision(version=4),
    ],
)
def test_dataset_revisions_increment_independently_on_reconciliation(
    revision_factory: Callable[
        [],
        domain.CatalogRevision
        | domain.InstructorRevision
        | domain.ResourceRevision
        | domain.AcademicStructureRevision,
    ],
) -> None:
    revision = revision_factory()
    assert not revision.record_reconciliation(
        inserted_count=0,
        updated_count=0,
        restored_count=0,
        deleted_count=0,
        at=NOW,
    )
    assert revision.version == 4

    assert revision.record_reconciliation(
        inserted_count=2,
        updated_count=1,
        restored_count=0,
        deleted_count=3,
        at=NOW,
    )
    assert revision.version == 5

    with pytest.raises(ValueError, match="negative"):
        revision.record_reconciliation(
            inserted_count=-1,
            updated_count=0,
            restored_count=0,
            deleted_count=0,
            at=NOW,
        )

    with pytest.raises(ValueError, match="UTC"):
        revision.record_reconciliation(
            inserted_count=1,
            updated_count=0,
            restored_count=0,
            deleted_count=0,
            at=NOW.replace(tzinfo=None),
        )


def test_catalog_hierarchy_validation_policies() -> None:
    subject_id = domain.CatalogItemId(uuid4())
    other_subject_id = domain.CatalogItemId(uuid4())
    course_id = domain.CatalogItemId(uuid4())
    chapter_id = domain.CatalogItemId(uuid4())
    section_id = domain.CatalogItemId(uuid4())
    other_course_id = domain.CatalogItemId(uuid4())

    nodes: dict[domain.CatalogItemId, domain.CatalogItemNode] = {
        subject_id: domain.CatalogItemNode(
            item_id=subject_id,
            parent_id=None,
            item_type=domain.CatalogItemType.SUBJECT,
        ),
        other_subject_id: domain.CatalogItemNode(
            item_id=other_subject_id,
            parent_id=None,
            item_type=domain.CatalogItemType.SUBJECT,
        ),
        course_id: domain.CatalogItemNode(
            item_id=course_id,
            parent_id=subject_id,
            item_type=domain.CatalogItemType.COURSE,
        ),
        chapter_id: domain.CatalogItemNode(
            item_id=chapter_id,
            parent_id=course_id,
            item_type=domain.CatalogItemType.CHAPTER,
        ),
        section_id: domain.CatalogItemNode(
            item_id=section_id,
            parent_id=chapter_id,
            item_type=domain.CatalogItemType.SECTION,
        ),
        other_course_id: domain.CatalogItemNode(
            item_id=other_course_id,
            parent_id=other_subject_id,
            item_type=domain.CatalogItemType.COURSE,
        ),
    }
    allowed_ids = frozenset({subject_id, course_id, chapter_id, section_id})

    # is_valid_section_leaf
    assert domain.is_valid_section_leaf(
        nodes, section_id=section_id, allowed_ids=allowed_ids
    )
    assert not domain.is_valid_section_leaf(
        nodes, section_id=chapter_id, allowed_ids=allowed_ids
    )
    assert not domain.is_valid_section_leaf(
        nodes, section_id=course_id, allowed_ids=allowed_ids
    )
    assert not domain.is_valid_section_leaf(
        nodes, section_id=section_id, allowed_ids=frozenset({section_id, chapter_id})
    )

    # is_valid_subject
    assert domain.is_valid_subject(
        nodes, subject_id=subject_id, allowed_ids=allowed_ids
    )
    assert not domain.is_valid_subject(
        nodes, subject_id=course_id, allowed_ids=allowed_ids
    )
    assert not domain.is_valid_subject(
        nodes, subject_id=other_subject_id, allowed_ids=allowed_ids
    )

    # is_valid_subject_section
    assert domain.is_valid_subject_section(
        nodes,
        subject_id=subject_id,
        section_id=section_id,
        allowed_ids=allowed_ids,
    )
    assert not domain.is_valid_subject_section(
        nodes,
        subject_id=other_subject_id,
        section_id=section_id,
        allowed_ids=allowed_ids,
    )
    assert not domain.is_valid_subject_section(
        nodes,
        subject_id=subject_id,
        section_id=chapter_id,
        allowed_ids=allowed_ids,
    )
    assert not domain.is_valid_subject_section(
        nodes,
        subject_id=subject_id,
        section_id=section_id,
        allowed_ids=frozenset({subject_id, chapter_id, section_id}),
    )


def test_static_academic_structure_registry() -> None:
    stages = domain.CANONICAL_STAGES
    assert len(stages) == 1
    assert stages[0].code is domain.EducationStageCode.UPPER_SECONDARY
    grades = domain.CANONICAL_GRADES
    assert len(grades) == 3
    assert tuple(g.ordinal for g in grades) == (10, 11, 12)
    tracks = domain.CANONICAL_TRACKS
    assert len(tracks) == 3
    assert tuple(t.code for t in tracks) == (
        domain.AcademicTrackCode.MATHEMATICS,
        domain.AcademicTrackCode.EXPERIMENTAL_SCIENCES,
        domain.AcademicTrackCode.HUMANITIES,
    )
    assert len(domain.CANONICAL_CURRICULA) == 9


def test_is_valid_curriculum_id() -> None:
    for curriculum in domain.CANONICAL_CURRICULA:
        assert domain.is_valid_curriculum_id(curriculum.curriculum_id)
    assert not domain.is_valid_curriculum_id(uuid4())


def test_get_selectable_curriculum_ids() -> None:
    # Grade 10 returns only itself
    c10_math = domain.CANONICAL_CURRICULA[0]  # CURRICULUM_10_MATH
    assert domain.get_selectable_curriculum_ids(c10_math.curriculum_id) == frozenset(
        {c10_math.curriculum_id}
    )

    # Grade 11 returns only itself
    c11_exp = domain.CANONICAL_CURRICULA[4]  # CURRICULUM_11_EXP
    assert domain.get_selectable_curriculum_ids(c11_exp.curriculum_id) == frozenset(
        {c11_exp.curriculum_id}
    )

    # Grade 12 returns 10, 11, 12 of its own track
    c12_math = domain.CANONICAL_CURRICULA[6]  # CURRICULUM_12_MATH
    selectable_12_math = domain.get_selectable_curriculum_ids(c12_math.curriculum_id)
    assert selectable_12_math == frozenset(
        {
            domain.CANONICAL_CURRICULA[0].curriculum_id,  # 10 Math
            domain.CANONICAL_CURRICULA[3].curriculum_id,  # 11 Math
            domain.CANONICAL_CURRICULA[6].curriculum_id,  # 12 Math
        }
    )

    # Unknown curriculum returns empty
    assert domain.get_selectable_curriculum_ids(uuid4()) == frozenset()


def test_get_academic_context() -> None:
    c10_math = domain.CANONICAL_CURRICULA[0]
    ctx10 = domain.get_academic_context(c10_math.curriculum_id)
    assert ctx10 is not None
    assert ctx10 == (10, "mathematics")

    c11_exp = domain.CANONICAL_CURRICULA[4]
    ctx11 = domain.get_academic_context(c11_exp.curriculum_id)
    assert ctx11 is not None
    assert ctx11 == (11, "experimental_sciences")

    c12_hum = domain.CANONICAL_CURRICULA[8]
    ctx12 = domain.get_academic_context(c12_hum.curriculum_id)
    assert ctx12 is not None
    assert ctx12 == (12, "humanities")

    assert domain.get_academic_context(uuid4()) is None


def test_get_curriculum_ids_for_grades() -> None:
    g10 = domain.CANONICAL_GRADES[0]
    g11 = domain.CANONICAL_GRADES[1]
    g12 = domain.CANONICAL_GRADES[2]

    res = domain.get_curriculum_ids_for_grades(frozenset({g10.grade_id, g11.grade_id}))
    assert res is not None
    assert len(res) == 6

    res_all = domain.get_curriculum_ids_for_grades(
        frozenset({g10.grade_id, g11.grade_id, g12.grade_id})
    )
    assert res_all is not None
    assert len(res_all) == 9

    assert domain.get_curriculum_ids_for_grades(frozenset()) == frozenset()
    assert domain.get_curriculum_ids_for_grades(frozenset({uuid4()})) is None
