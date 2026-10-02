from uuid import UUID

from .catalog import CatalogManifestItem
from .curriculum import (
    AcademicStructureManifest,
    AcademicTrackManifestItem,
    CurriculumManifestItem,
    EducationStageManifestItem,
    GradeManifestItem,
)
from .instructor import InstructorManifestItem
from .resource import ResourceManifestItem
from .types import (
    AcademicTrackCode,
    AcademicTrackId,
    CatalogItemId,
    CatalogItemType,
    CurriculumId,
    EducationStageCode,
    EducationStageId,
    GradeId,
    InstructorId,
    ResourceId,
)

MATHEMATICS_ID = CatalogItemId(UUID("01a03939-58c4-7305-9dba-dea380ee961d"))
GRADE_ELEVEN_MATHEMATICS_ID = CatalogItemId(
    UUID("01a03939-58c5-79f6-abcf-c421d7291dff")
)
FUNCTION_ID = CatalogItemId(UUID("01a03939-58c6-7759-90e6-3bc11fb7bebc"))
TRIGONOMETRY_ID = CatalogItemId(UUID("01a03939-58c7-7257-96e4-0231a4d76c20"))
DERIVATIVE_ID = CatalogItemId(UUID("01a03939-58c8-7f68-9fa4-869237f1c4d8"))
DERIVATIVE_DEFINITION_ID = CatalogItemId(UUID("01a03939-58c9-7182-8113-970d45957c32"))
DERIVATIVE_RULES_ID = CatalogItemId(UUID("01a03939-58ca-7a31-9d81-db70b1da5cdd"))
DERIVATIVE_APPLICATION_ID = CatalogItemId(UUID("01a03939-58cb-7c7d-a041-b041f644d108"))

CATALOG_ITEM_MANIFEST: tuple[CatalogManifestItem, ...] = (
    CatalogManifestItem(
        item_id=MATHEMATICS_ID,
        parent_id=None,
        name="ریاضی",
        item_type=CatalogItemType.SUBJECT,
    ),
    CatalogManifestItem(
        item_id=GRADE_ELEVEN_MATHEMATICS_ID,
        parent_id=MATHEMATICS_ID,
        name="ریاضی یازدهم",
        item_type=CatalogItemType.COURSE,
    ),
    CatalogManifestItem(
        item_id=FUNCTION_ID,
        parent_id=GRADE_ELEVEN_MATHEMATICS_ID,
        name="تابع",
        item_type=CatalogItemType.SECTION,
    ),
    CatalogManifestItem(
        item_id=TRIGONOMETRY_ID,
        parent_id=GRADE_ELEVEN_MATHEMATICS_ID,
        name="مثلثات",
        item_type=CatalogItemType.SECTION,
    ),
    CatalogManifestItem(
        item_id=DERIVATIVE_ID,
        parent_id=GRADE_ELEVEN_MATHEMATICS_ID,
        name="مشتق",
        item_type=CatalogItemType.SECTION,
    ),
    CatalogManifestItem(
        item_id=DERIVATIVE_DEFINITION_ID,
        parent_id=DERIVATIVE_ID,
        name="تعریف مشتق",
        item_type=CatalogItemType.SUBTOPIC,
    ),
    CatalogManifestItem(
        item_id=DERIVATIVE_RULES_ID,
        parent_id=DERIVATIVE_ID,
        name="قواعد مشتق",
        item_type=CatalogItemType.SUBTOPIC,
    ),
    CatalogManifestItem(
        item_id=DERIVATIVE_APPLICATION_ID,
        parent_id=DERIVATIVE_ID,
        name="کاربرد مشتق",
        item_type=CatalogItemType.SUBTOPIC,
    ),
)


ELEMENTARY_STAGE_ID = EducationStageId(UUID("0199a000-0000-7000-8000-000000000001"))
LOWER_SECONDARY_STAGE_ID = EducationStageId(
    UUID("0199a000-0000-7000-8000-000000000002")
)
UPPER_SECONDARY_STAGE_ID = EducationStageId(
    UUID("0199a000-0000-7000-8000-000000000003")
)

MATHEMATICS_TRACK_ID = AcademicTrackId(UUID("0199a000-0000-7000-8000-000000000101"))
EXPERIMENTAL_SCIENCES_TRACK_ID = AcademicTrackId(
    UUID("0199a000-0000-7000-8000-000000000102")
)
HUMANITIES_TRACK_ID = AcademicTrackId(UUID("0199a000-0000-7000-8000-000000000103"))

_GRADE_NAMES: tuple[str, ...] = (
    "اول",
    "دوم",
    "سوم",
    "چهارم",
    "پنجم",
    "ششم",
    "هفتم",
    "هشتم",
    "نهم",
    "دهم",
    "یازدهم",
    "دوازدهم",
)
GRADE_IDS: tuple[GradeId, ...] = tuple(
    GradeId(UUID(f"0199a000-0000-7000-8000-{200 + ordinal:012d}"))
    for ordinal in range(1, 13)
)


def _stage_id_for_grade(ordinal: int) -> EducationStageId:
    if ordinal <= 6:
        return ELEMENTARY_STAGE_ID

    if ordinal <= 9:
        return LOWER_SECONDARY_STAGE_ID

    return UPPER_SECONDARY_STAGE_ID


EDUCATION_STAGE_MANIFEST: tuple[EducationStageManifestItem, ...] = (
    EducationStageManifestItem(
        stage_id=ELEMENTARY_STAGE_ID,
        code=EducationStageCode.ELEMENTARY,
        name="ابتدایی",
        position=0,
    ),
    EducationStageManifestItem(
        stage_id=LOWER_SECONDARY_STAGE_ID,
        code=EducationStageCode.LOWER_SECONDARY,
        name="متوسطه اول",
        position=1,
    ),
    EducationStageManifestItem(
        stage_id=UPPER_SECONDARY_STAGE_ID,
        code=EducationStageCode.UPPER_SECONDARY,
        name="متوسطه دوم",
        position=2,
    ),
)

GRADE_MANIFEST: tuple[GradeManifestItem, ...] = tuple(
    GradeManifestItem(
        grade_id=GRADE_IDS[ordinal - 1],
        stage_id=_stage_id_for_grade(ordinal),
        code=f"grade_{ordinal}",
        name=name,
        ordinal=ordinal,
        position=ordinal - 1,
    )
    for ordinal, name in enumerate(_GRADE_NAMES, start=1)
)

ACADEMIC_TRACK_MANIFEST: tuple[AcademicTrackManifestItem, ...] = (
    AcademicTrackManifestItem(
        track_id=MATHEMATICS_TRACK_ID,
        code=AcademicTrackCode.MATHEMATICS,
        name="ریاضی",
        position=0,
    ),
    AcademicTrackManifestItem(
        track_id=EXPERIMENTAL_SCIENCES_TRACK_ID,
        code=AcademicTrackCode.EXPERIMENTAL_SCIENCES,
        name="تجربی",
        position=1,
    ),
    AcademicTrackManifestItem(
        track_id=HUMANITIES_TRACK_ID,
        code=AcademicTrackCode.HUMANITIES,
        name="انسانی",
        position=2,
    ),
)

_TRACK_IDS: tuple[AcademicTrackId, ...] = tuple(
    item.track_id for item in ACADEMIC_TRACK_MANIFEST
)

CURRICULUM_MANIFEST: tuple[CurriculumManifestItem, ...] = tuple(
    # This block builds the static list of all valid school curricula.
    # It produces 18 CurriculumManifestItem objects:
    # - Grades 1–9: one curriculum per grade, with no academic track → 9 curricula.
    # - Grades 10–12: three curricula per grade—Mathematics, Experimental Sciences, and Humanities → 9 curricula.
    # Total: 18 curricula.
    CurriculumManifestItem(
        curriculum_id=CurriculumId(
            UUID(
                f"0199a000-0000-7000-8000-{300 + ordinal:012d}"
                if track_id is None
                else f"0199a000-0000-7000-8000-"
                f"{400 + ((ordinal - 10) * 3) + _TRACK_IDS.index(track_id):012d}"
            )
        ),
        grade_id=GRADE_IDS[ordinal - 1],
        track_id=track_id,
        catalog_ids=(GRADE_ELEVEN_MATHEMATICS_ID,)
        if ordinal == 11 and track_id == MATHEMATICS_TRACK_ID
        else (),
    )
    for ordinal in range(1, 13)
    for track_id in ((_TRACK_IDS) if ordinal >= 10 else (None,))
)

# Increment when the bundled academic structure changes so clients can detect drift.
ACADEMIC_STRUCTURE_MANIFEST_REVISION = 1
ACADEMIC_STRUCTURE_MANIFEST = AcademicStructureManifest(
    revision=ACADEMIC_STRUCTURE_MANIFEST_REVISION,
    stages=EDUCATION_STAGE_MANIFEST,
    grades=GRADE_MANIFEST,
    tracks=ACADEMIC_TRACK_MANIFEST,
    curricula=CURRICULUM_MANIFEST,
)

SAMPLE_TEACHER_ID = InstructorId(UUID("01a048d1-b2dc-7192-9f1f-dbb249392980"))
MAZ_RESOURCE_ID = ResourceId(UUID("01a048d1-b2dd-7076-86eb-02c7141157cd"))
GHALAMCHI_RESOURCE_ID = ResourceId(UUID("01a048d1-b2dd-7076-86eb-02c7142357cd"))
GAJ_RESOURCE_ID = ResourceId(UUID("01a048d1-b2dd-7054-86eb-02c7141157cd"))


INSTRUCTOR_MANIFEST: tuple[InstructorManifestItem, ...] = (
    InstructorManifestItem(
        instructor_id=SAMPLE_TEACHER_ID,
        name="استاد کیانی",
        catalog_ids=(MATHEMATICS_ID, DERIVATIVE_ID),
    ),
)

RESOURCE_MANIFEST: tuple[ResourceManifestItem, ...] = (
    ResourceManifestItem(resource_id=MAZ_RESOURCE_ID, name="ماز"),
    ResourceManifestItem(resource_id=GHALAMCHI_RESOURCE_ID, name="قلم چی"),
    ResourceManifestItem(resource_id=GAJ_RESOURCE_ID, name="گاج"),
)
