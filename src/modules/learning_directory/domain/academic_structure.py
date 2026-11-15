from uuid import UUID

from . import types
from .curriculum import (
    AcademicTrackManifestItem,
    CurriculumManifestItem,
    EducationStageManifestItem,
    GradeManifestItem,
)

# ---------------------------------------------------------------------------
# 1. Canonical Stage
# ---------------------------------------------------------------------------
STAGE_UPPER_SECONDARY = EducationStageManifestItem(
    stage_id=types.EducationStageId(UUID("0199a000-0000-7000-8000-000000000003")),
    code=types.EducationStageCode.UPPER_SECONDARY,
    name="متوسطه دوم",
    position=0,
)

# ---------------------------------------------------------------------------
# 2. Canonical Grades (10, 11, 12)
# ---------------------------------------------------------------------------
GRADE_10 = GradeManifestItem(
    grade_id=types.GradeId(UUID("0199a000-0000-7000-8000-000000000210")),
    stage_id=STAGE_UPPER_SECONDARY.stage_id,
    code="grade_10",
    name="دهم",
    ordinal=10,
    position=0,
)
GRADE_11 = GradeManifestItem(
    grade_id=types.GradeId(UUID("0199a000-0000-7000-8000-000000000211")),
    stage_id=STAGE_UPPER_SECONDARY.stage_id,
    code="grade_11",
    name="یازدهم",
    ordinal=11,
    position=1,
)
GRADE_12 = GradeManifestItem(
    grade_id=types.GradeId(UUID("0199a000-0000-7000-8000-000000000212")),
    stage_id=STAGE_UPPER_SECONDARY.stage_id,
    code="grade_12",
    name="دوازدهم",
    ordinal=12,
    position=2,
)

# ---------------------------------------------------------------------------
# 3. Canonical Tracks
# ---------------------------------------------------------------------------
TRACK_MATHEMATICS = AcademicTrackManifestItem(
    track_id=types.AcademicTrackId(UUID("0199a000-0000-7000-8000-000000000101")),
    code=types.AcademicTrackCode.MATHEMATICS,
    name="ریاضی",
    position=0,
)
TRACK_EXPERIMENTAL_SCIENCES = AcademicTrackManifestItem(
    track_id=types.AcademicTrackId(UUID("0199a000-0000-7000-8000-000000000102")),
    code=types.AcademicTrackCode.EXPERIMENTAL_SCIENCES,
    name="تجربی",
    position=1,
)
TRACK_HUMANITIES = AcademicTrackManifestItem(
    track_id=types.AcademicTrackId(UUID("0199a000-0000-7000-8000-000000000103")),
    code=types.AcademicTrackCode.HUMANITIES,
    name="انسانی",
    position=2,
)

# ---------------------------------------------------------------------------
# 4. Canonical Curricula (9 combinations: 3 grades x 3 tracks)
# ---------------------------------------------------------------------------
CURRICULUM_10_MATH = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000400")),
    grade_id=GRADE_10.grade_id,
    track_id=TRACK_MATHEMATICS.track_id,
    catalog_ids=(),
)
CURRICULUM_10_EXP = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000401")),
    grade_id=GRADE_10.grade_id,
    track_id=TRACK_EXPERIMENTAL_SCIENCES.track_id,
    catalog_ids=(),
)
CURRICULUM_10_HUM = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000402")),
    grade_id=GRADE_10.grade_id,
    track_id=TRACK_HUMANITIES.track_id,
    catalog_ids=(),
)
CURRICULUM_11_MATH = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000403")),
    grade_id=GRADE_11.grade_id,
    track_id=TRACK_MATHEMATICS.track_id,
    catalog_ids=(),
)
CURRICULUM_11_EXP = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000404")),
    grade_id=GRADE_11.grade_id,
    track_id=TRACK_EXPERIMENTAL_SCIENCES.track_id,
    catalog_ids=(),
)
CURRICULUM_11_HUM = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000405")),
    grade_id=GRADE_11.grade_id,
    track_id=TRACK_HUMANITIES.track_id,
    catalog_ids=(),
)
CURRICULUM_12_MATH = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000406")),
    grade_id=GRADE_12.grade_id,
    track_id=TRACK_MATHEMATICS.track_id,
    catalog_ids=(),
)
CURRICULUM_12_EXP = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000407")),
    grade_id=GRADE_12.grade_id,
    track_id=TRACK_EXPERIMENTAL_SCIENCES.track_id,
    catalog_ids=(),
)
CURRICULUM_12_HUM = CurriculumManifestItem(
    curriculum_id=types.CurriculumId(UUID("0199a000-0000-7000-8000-000000000408")),
    grade_id=GRADE_12.grade_id,
    track_id=TRACK_HUMANITIES.track_id,
    catalog_ids=(),
)

CANONICAL_STAGES: tuple[EducationStageManifestItem, ...] = (STAGE_UPPER_SECONDARY,)
CANONICAL_GRADES: tuple[GradeManifestItem, ...] = (GRADE_10, GRADE_11, GRADE_12)
CANONICAL_TRACKS: tuple[AcademicTrackManifestItem, ...] = (
    TRACK_MATHEMATICS,
    TRACK_EXPERIMENTAL_SCIENCES,
    TRACK_HUMANITIES,
)
CANONICAL_CURRICULA: tuple[CurriculumManifestItem, ...] = (
    CURRICULUM_10_MATH,
    CURRICULUM_10_EXP,
    CURRICULUM_10_HUM,
    CURRICULUM_11_MATH,
    CURRICULUM_11_EXP,
    CURRICULUM_11_HUM,
    CURRICULUM_12_MATH,
    CURRICULUM_12_EXP,
    CURRICULUM_12_HUM,
)

# ---------------------------------------------------------------------------
# 5. Pre-Indexed In-Memory Lookups (O(1) in RAM)
# ---------------------------------------------------------------------------
_CURRICULA_BY_ID: dict[types.CurriculumId, CurriculumManifestItem] = {
    c.curriculum_id: c for c in CANONICAL_CURRICULA
}
_GRADES_BY_ID: dict[types.GradeId, GradeManifestItem] = {
    g.grade_id: g for g in CANONICAL_GRADES
}
_TRACKS_BY_ID: dict[types.AcademicTrackId, AcademicTrackManifestItem] = {
    t.track_id: t for t in CANONICAL_TRACKS
}

_SELECTABLE_CURRICULA_BY_ID: dict[types.CurriculumId, frozenset[types.CurriculumId]] = {
    # Grade 10: only own curriculum
    CURRICULUM_10_MATH.curriculum_id: frozenset({CURRICULUM_10_MATH.curriculum_id}),
    CURRICULUM_10_EXP.curriculum_id: frozenset({CURRICULUM_10_EXP.curriculum_id}),
    CURRICULUM_10_HUM.curriculum_id: frozenset({CURRICULUM_10_HUM.curriculum_id}),
    # Grade 11: only own curriculum
    CURRICULUM_11_MATH.curriculum_id: frozenset({CURRICULUM_11_MATH.curriculum_id}),
    CURRICULUM_11_EXP.curriculum_id: frozenset({CURRICULUM_11_EXP.curriculum_id}),
    CURRICULUM_11_HUM.curriculum_id: frozenset({CURRICULUM_11_HUM.curriculum_id}),
    # Grade 12: all 3 grades in the student's track (Konkur invariant)
    CURRICULUM_12_MATH.curriculum_id: frozenset(
        {
            CURRICULUM_10_MATH.curriculum_id,
            CURRICULUM_11_MATH.curriculum_id,
            CURRICULUM_12_MATH.curriculum_id,
        }
    ),
    CURRICULUM_12_EXP.curriculum_id: frozenset(
        {
            CURRICULUM_10_EXP.curriculum_id,
            CURRICULUM_11_EXP.curriculum_id,
            CURRICULUM_12_EXP.curriculum_id,
        }
    ),
    CURRICULUM_12_HUM.curriculum_id: frozenset(
        {
            CURRICULUM_10_HUM.curriculum_id,
            CURRICULUM_11_HUM.curriculum_id,
            CURRICULUM_12_HUM.curriculum_id,
        }
    ),
}

_ACADEMIC_CONTEXT_BY_ID: dict[types.CurriculumId, tuple[int, str]] = {}
for _curriculum in CANONICAL_CURRICULA:
    _grade = _GRADES_BY_ID[_curriculum.grade_id]
    assert _curriculum.track_id is not None
    _track = _TRACKS_BY_ID[_curriculum.track_id]
    _ACADEMIC_CONTEXT_BY_ID[_curriculum.curriculum_id] = (
        _grade.ordinal,
        _track.code.value,
    )


def is_valid_curriculum_id(curriculum_id: UUID) -> bool:
    return types.CurriculumId(curriculum_id) in _CURRICULA_BY_ID


def get_selectable_curriculum_ids(student_curriculum_id: UUID) -> frozenset[UUID]:
    matches = _SELECTABLE_CURRICULA_BY_ID.get(
        types.CurriculumId(student_curriculum_id), frozenset()
    )
    return frozenset(UUID(str(cid)) for cid in matches)


def get_curriculum_ids_for_grades(
    grade_ids: frozenset[UUID],
) -> frozenset[UUID] | None:
    grade_id_types = frozenset(types.GradeId(gid) for gid in grade_ids)
    known_grade_ids = frozenset(_GRADES_BY_ID.keys())
    if not grade_id_types.issubset(known_grade_ids):
        return None

    return frozenset(
        UUID(str(c.curriculum_id))
        for c in CANONICAL_CURRICULA
        if c.grade_id in grade_id_types
    )


def get_academic_context(curriculum_id: UUID) -> tuple[int, str] | None:
    return _ACADEMIC_CONTEXT_BY_ID.get(types.CurriculumId(curriculum_id))
