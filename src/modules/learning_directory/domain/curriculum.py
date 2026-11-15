from dataclasses import dataclass
from datetime import datetime

from src.shared.const import AggregateRoot

from . import errors, types
from .catalog import CatalogManifestItem


@dataclass(frozen=True, kw_only=True)
class EducationStageManifestItem:
    stage_id: types.EducationStageId
    code: types.EducationStageCode
    name: str
    position: int


@dataclass(frozen=True, kw_only=True)
class GradeManifestItem:
    grade_id: types.GradeId
    stage_id: types.EducationStageId
    code: str
    name: str
    ordinal: int
    position: int


@dataclass(frozen=True, kw_only=True)
class AcademicTrackManifestItem:
    track_id: types.AcademicTrackId
    code: types.AcademicTrackCode
    name: str
    position: int


@dataclass(frozen=True, kw_only=True)
class CurriculumManifestItem:
    curriculum_id: types.CurriculumId
    grade_id: types.GradeId
    track_id: types.AcademicTrackId | None
    catalog_ids: tuple[types.CatalogItemId, ...]


@dataclass(frozen=True, kw_only=True)
class AcademicStructureManifest:
    revision: int
    stages: tuple[EducationStageManifestItem, ...]
    grades: tuple[GradeManifestItem, ...]
    tracks: tuple[AcademicTrackManifestItem, ...]
    curricula: tuple[CurriculumManifestItem, ...]


def _validate_named_items(
    values: tuple[tuple[object, object, str, int], ...], *, kind: str
) -> None:
    identifiers: set[object] = set()
    codes: set[object] = set()
    positions: set[int] = set()
    for identifier, code, name, position in values:
        if identifier in identifiers or code in codes:
            raise errors.InvalidCurriculumManifest(
                f"{kind} IDs and codes must be unique"
            )

        if position < 0 or position in positions:
            raise errors.InvalidCurriculumManifest(
                f"{kind} positions must be unique and nonnegative"
            )

        if not name.strip() or len(name) > 100:
            raise errors.InvalidCurriculumManifest(
                f"{kind} names must contain between 1 and 100 characters"
            )

        identifiers.add(identifier)
        codes.add(code)
        positions.add(position)


def validate_academic_structure_manifest(
    manifest: AcademicStructureManifest,
    *,
    catalog_items: tuple[CatalogManifestItem, ...],
) -> AcademicStructureManifest:
    if manifest.revision <= 0:
        raise errors.InvalidCurriculumManifest("manifest revision must be positive")

    _validate_named_items(
        tuple(
            (item.stage_id, item.code, item.name, item.position)
            for item in manifest.stages
        ),
        kind="education stage",
    )
    _validate_named_items(
        tuple(
            (item.grade_id, item.code, item.name, item.position)
            for item in manifest.grades
        ),
        kind="grade",
    )
    _validate_named_items(
        tuple(
            (item.track_id, item.code, item.name, item.position)
            for item in manifest.tracks
        ),
        kind="academic track",
    )

    stages_by_id = {item.stage_id: item for item in manifest.stages}
    if {item.code for item in manifest.stages} != set(types.EducationStageCode):
        raise errors.InvalidCurriculumManifest(
            "all supported education stages are required"
        )

    if {item.code for item in manifest.tracks} != set(types.AcademicTrackCode):
        raise errors.InvalidCurriculumManifest(
            "all supported academic tracks are required"
        )

    grades_by_id: dict[types.GradeId, GradeManifestItem] = {}
    ordinals: set[int] = set()
    for grade_item in manifest.grades:
        if grade_item.stage_id not in stages_by_id:
            raise errors.InvalidCurriculumManifest("every grade must reference a stage")

        if grade_item.grade_id in grades_by_id or grade_item.ordinal in ordinals:
            raise errors.InvalidCurriculumManifest(
                "grade IDs and ordinals must be unique"
            )

        expected_stage = types.EducationStageCode.UPPER_SECONDARY
        if grade_item.ordinal not in {10, 11, 12} or (
            stages_by_id[grade_item.stage_id].code is not expected_stage
        ):
            raise errors.InvalidCurriculumManifest("grade stage boundaries are invalid")

        grades_by_id[grade_item.grade_id] = grade_item
        ordinals.add(grade_item.ordinal)
    if ordinals != {10, 11, 12}:
        raise errors.InvalidCurriculumManifest("grades ten through twelve are required")

    track_ids = {item.track_id for item in manifest.tracks}
    catalog_ids = {item.item_id for item in catalog_items}
    curriculum_ids: set[types.CurriculumId] = set()
    combinations: set[tuple[types.GradeId, types.AcademicTrackId | None]] = set()
    for curriculum in manifest.curricula:
        if curriculum.curriculum_id in curriculum_ids:
            raise errors.InvalidCurriculumManifest("curriculum IDs must be unique")

        curriculum_grade = grades_by_id.get(curriculum.grade_id)
        if curriculum_grade is None:
            raise errors.InvalidCurriculumManifest(
                "every curriculum must reference a grade"
            )

        if curriculum.track_id is None:
            raise errors.InvalidCurriculumManifest(
                "upper-secondary curricula require an academic track"
            )

        if curriculum.track_id not in track_ids:
            raise errors.InvalidCurriculumManifest("curriculum track is missing")

        combination = (curriculum.grade_id, curriculum.track_id)
        if combination in combinations:
            raise errors.InvalidCurriculumManifest(
                "curriculum combinations must be unique"
            )

        if len(set(curriculum.catalog_ids)) != len(curriculum.catalog_ids):
            raise errors.InvalidCurriculumManifest(
                "curriculum catalog IDs must be unique"
            )

        if not set(curriculum.catalog_ids).issubset(catalog_ids):
            raise errors.InvalidCurriculumManifest("curriculum catalog item is missing")

        curriculum_ids.add(curriculum.curriculum_id)
        combinations.add(combination)

    expected_combinations = {
        (grade_id, track_id) for grade_id in grades_by_id for track_id in track_ids
    }
    if combinations != expected_combinations:
        raise errors.InvalidCurriculumManifest(
            "all upper-secondary grade and track combinations are required"
        )

    return manifest


class AcademicStructureRevision(AggregateRoot):
    def __init__(self, *, version: int) -> None:
        super().__init__()
        if version < 0:
            raise ValueError("academic structure version must not be negative")
        self.version = version

    def record_reconciliation(
        self,
        *,
        inserted_count: int,
        updated_count: int,
        restored_count: int,
        deleted_count: int,
        at: datetime,
    ) -> bool:
        counts = (inserted_count, updated_count, restored_count, deleted_count)
        if any(count < 0 for count in counts):
            raise ValueError("academic reconciliation counts must not be negative")

        if not any(counts):
            return False

        offset = at.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError("academic timestamps must be timezone-aware UTC")

        self.version += 1

        return True
