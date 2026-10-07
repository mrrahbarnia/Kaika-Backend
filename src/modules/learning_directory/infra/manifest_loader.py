from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

from .. import domain


class ManifestLoadError(RuntimeError):
    """Raised when bundled Learning Directory data cannot be loaded."""


class _ManifestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _CatalogItemModel(_ManifestModel):
    item_id: UUID
    parent_id: UUID | None
    name: str
    item_type: domain.CatalogItemType


class _CatalogFragmentModel(_ManifestModel):
    schema_version: Literal[1]
    items: tuple[_CatalogItemModel, ...]


class _InstructorModel(_ManifestModel):
    instructor_id: UUID
    name: str
    catalog_ids: tuple[UUID, ...]


class _InstructorManifestModel(_ManifestModel):
    schema_version: Literal[1]
    items: tuple[_InstructorModel, ...]


class _ResourceModel(_ManifestModel):
    resource_id: UUID
    name: str


class _ResourceManifestModel(_ManifestModel):
    schema_version: Literal[1]
    items: tuple[_ResourceModel, ...]


class _EducationStageModel(_ManifestModel):
    stage_id: UUID
    code: domain.EducationStageCode
    name: str
    position: int


class _GradeModel(_ManifestModel):
    grade_id: UUID
    stage_id: UUID
    code: str
    name: str
    ordinal: int
    position: int


class _AcademicTrackModel(_ManifestModel):
    track_id: UUID
    code: domain.AcademicTrackCode
    name: str
    position: int


class _CurriculumModel(_ManifestModel):
    curriculum_id: UUID
    grade_id: UUID
    track_id: UUID | None
    catalog_ids: tuple[UUID, ...]


class _AcademicStructureManifestModel(_ManifestModel):
    schema_version: Literal[1]
    revision: int
    stages: tuple[_EducationStageModel, ...]
    grades: tuple[_GradeModel, ...]
    tracks: tuple[_AcademicTrackModel, ...]
    curricula: tuple[_CurriculumModel, ...]


@dataclass(frozen=True, kw_only=True)
class DirectoryManifests:
    catalog: tuple[domain.CatalogManifestItem, ...]
    instructors: tuple[domain.InstructorManifestItem, ...]
    resources: tuple[domain.ResourceManifestItem, ...]
    academic: domain.AcademicStructureManifest


def _parse_manifest[T: BaseModel](
    resource: Traversable, model_type: type[T]
) -> T:
    try:
        payload = resource.read_text(encoding="utf-8")
        return model_type.model_validate_json(payload, strict=True)
    except (OSError, UnicodeError, ValidationError) as error:
        raise ManifestLoadError(
            f"learning directory manifest {resource.name!r} is invalid"
        ) from error


def _catalog_items(root: Traversable) -> tuple[domain.CatalogManifestItem, ...]:
    catalog_root = root.joinpath("catalog")
    try:
        resources = tuple(
            sorted(
                (
                    resource
                    for resource in catalog_root.iterdir()
                    if resource.name.endswith(".json")
                ),
                key=lambda resource: resource.name,
            )
        )
    except OSError as error:
        raise ManifestLoadError(
            "learning directory catalog manifest directory is unavailable"
        ) from error

    if not resources:
        raise ManifestLoadError("learning directory catalog has no manifest fragments")

    items: list[domain.CatalogManifestItem] = []
    for resource in resources:
        fragment = _parse_manifest(resource, _CatalogFragmentModel)
        items.extend(
            domain.CatalogManifestItem(
                item_id=domain.CatalogItemId(item.item_id),
                parent_id=(
                    domain.CatalogItemId(item.parent_id)
                    if item.parent_id is not None
                    else None
                ),
                name=item.name,
                item_type=item.item_type,
            )
            for item in fragment.items
        )
    return tuple(items)


def _academic_structure(
    root: Traversable,
) -> domain.AcademicStructureManifest:
    manifest = _parse_manifest(
        root.joinpath("academic_structure.json"), _AcademicStructureManifestModel
    )
    return domain.AcademicStructureManifest(
        revision=manifest.revision,
        stages=tuple(
            domain.EducationStageManifestItem(
                stage_id=domain.EducationStageId(item.stage_id),
                code=item.code,
                name=item.name,
                position=item.position,
            )
            for item in manifest.stages
        ),
        grades=tuple(
            domain.GradeManifestItem(
                grade_id=domain.GradeId(item.grade_id),
                stage_id=domain.EducationStageId(item.stage_id),
                code=item.code,
                name=item.name,
                ordinal=item.ordinal,
                position=item.position,
            )
            for item in manifest.grades
        ),
        tracks=tuple(
            domain.AcademicTrackManifestItem(
                track_id=domain.AcademicTrackId(item.track_id),
                code=item.code,
                name=item.name,
                position=item.position,
            )
            for item in manifest.tracks
        ),
        curricula=tuple(
            domain.CurriculumManifestItem(
                curriculum_id=domain.CurriculumId(item.curriculum_id),
                grade_id=domain.GradeId(item.grade_id),
                track_id=(
                    domain.AcademicTrackId(item.track_id)
                    if item.track_id is not None
                    else None
                ),
                catalog_ids=tuple(
                    domain.CatalogItemId(catalog_id)
                    for catalog_id in item.catalog_ids
                ),
            )
            for item in manifest.curricula
        ),
    )


def _instructors(
    root: Traversable,
) -> tuple[domain.InstructorManifestItem, ...]:
    manifest = _parse_manifest(
        root.joinpath("instructors.json"), _InstructorManifestModel
    )
    return tuple(
        domain.InstructorManifestItem(
            instructor_id=domain.InstructorId(item.instructor_id),
            name=item.name,
            catalog_ids=tuple(
                domain.CatalogItemId(catalog_id) for catalog_id in item.catalog_ids
            ),
        )
        for item in manifest.items
    )


def _resources(root: Traversable) -> tuple[domain.ResourceManifestItem, ...]:
    manifest = _parse_manifest(
        root.joinpath("resources.json"), _ResourceManifestModel
    )
    return tuple(
        domain.ResourceManifestItem(
            resource_id=domain.ResourceId(item.resource_id), name=item.name
        )
        for item in manifest.items
    )


@cache
def get_bundled_directory_manifests() -> DirectoryManifests:
    root = files("src.modules.learning_directory.manifests")
    catalog = domain.validate_catalog_manifest(_catalog_items(root))
    academic = domain.validate_academic_structure_manifest(
        _academic_structure(root), catalog_items=catalog
    )
    instructors = domain.validate_instructor_manifest(
        _instructors(root), catalog_items=catalog
    )
    resources = domain.validate_resource_manifest(_resources(root))
    return DirectoryManifests(
        catalog=catalog,
        instructors=instructors,
        resources=resources,
        academic=academic,
    )
