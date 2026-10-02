import re
from typing import Annotated, Literal, TypedDict

from fastapi import APIRouter, Depends, Header, Path, Response, status

from src.shared.entrypoint import AppBaseException, documented_errors

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/learning-directory", tags=["learning-directory"])


class EtagPatternsDictType(TypedDict):
    catalog_items: re.Pattern[str]
    instructors: re.Pattern[str]
    resources: re.Pattern[str]
    academic_structure: re.Pattern[str]


_ETAG_PATTERNS: EtagPatternsDictType = {
    "catalog_items": re.compile(r'(?:W/)?"catalog-items-v(?P<version>\d+)"'),
    "instructors": re.compile(r'(?:W/)?"instructors-v(?P<version>\d+)"'),
    "resources": re.compile(r'(?:W/)?"resources-v(?P<version>\d+)"'),
    "academic_structure": re.compile(r'(?:W/)?"academic-structure-v(?P<version>\d+)"'),
}


def _etag(
    dataset: Literal["catalog_items", "instructors", "resources", "academic_structure"],
    version: int,
) -> str:
    name = dataset.replace("_", "-")
    return f'"{name}-v{version}"'


def _conditional_versions(
    if_none_match: str | None,
    *,
    dataset: Literal["catalog_items", "instructors", "resources", "academic_structure"],
) -> tuple[frozenset[int], bool]:
    if if_none_match is None:
        return frozenset(), False

    versions: set[int] = set()
    pattern = _ETAG_PATTERNS[dataset]

    for candidate in if_none_match.split(","):
        normalized = candidate.strip()
        if normalized == "*":
            return frozenset(), True

        match = pattern.fullmatch(normalized)
        if match is not None:
            versions.add(int(match.group("version")))

    return frozenset(versions), False


def _headers(
    dataset: Literal["catalog_items", "instructors", "resources", "academic_structure"],
    version: int,
) -> dict[str, str]:
    return {"ETag": _etag(dataset, version), "Cache-Control": "no-cache"}


_CURRICULUM_CATALOG_ETAG = re.compile(
    r'(?:W/)?"catalog-items-v(?P<catalog>\d+)-academic-v(?P<academic>\d+)"'
)


def _curriculum_catalog_versions(
    if_none_match: str | None,
) -> tuple[frozenset[tuple[int, int]], bool]:
    if if_none_match is None:
        return frozenset(), False
    versions: set[tuple[int, int]] = set()
    for candidate in if_none_match.split(","):
        normalized = candidate.strip()
        if normalized == "*":
            return frozenset(), True
        match = _CURRICULUM_CATALOG_ETAG.fullmatch(normalized)
        if match is not None:
            versions.add((int(match.group("catalog")), int(match.group("academic"))))
    return frozenset(versions), False


def _curriculum_catalog_headers(
    catalog_version: int, academic_version: int
) -> dict[str, str]:
    return {
        "ETag": f'"catalog-items-v{catalog_version}-academic-v{academic_version}"',
        "Cache-Control": "no-cache",
    }


@router.get(
    "/academic-structure",
    status_code=status.HTTP_200_OK,
    response_model=dtos.AcademicStructureOut,
    response_description="Active academic structure retrieved.",
    summary="Get academic structure",
    responses={
        **documented_errors({}),
        status.HTTP_200_OK: {
            "description": "Active academic structure retrieved.",
            "headers": {
                "ETag": {
                    "description": (
                        "Strong validator containing the current persisted academic "
                        "dataset version."
                    ),
                    "schema": {
                        "type": "string",
                        "example": '"academic-structure-v3"',
                    },
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
            "content": {
                "application/json": {
                    "examples": {
                        "upper_secondary_excerpt": {
                            "summary": (
                                "Representative upper-secondary curriculum structure"
                            ),
                            "description": (
                                "The real response contains every active stage, grade, "
                                "track, and curriculum."
                            ),
                            "value": {
                                "manifest_revision": 1,
                                "stages": [
                                    {
                                        "id": ("0199a000-0000-7000-8000-000000000003"),
                                        "code": "upper_secondary",
                                        "name": "متوسطه دوم",
                                        "grades": [
                                            {
                                                "id": (
                                                    "0199a000-0000-7000-8000-"
                                                    "000000000211"
                                                ),
                                                "code": "grade_11",
                                                "name": "یازدهم",
                                                "ordinal": 11,
                                                "curricula": [
                                                    {
                                                        "id": (
                                                            "0199a000-0000-7000-"
                                                            "8000-000000000403"
                                                        ),
                                                        "track_id": (
                                                            "0199a000-0000-7000-"
                                                            "8000-000000000101"
                                                        ),
                                                    },
                                                    {
                                                        "id": (
                                                            "0199a000-0000-7000-"
                                                            "8000-000000000404"
                                                        ),
                                                        "track_id": (
                                                            "0199a000-0000-7000-"
                                                            "8000-000000000102"
                                                        ),
                                                    },
                                                    {
                                                        "id": (
                                                            "0199a000-0000-7000-"
                                                            "8000-000000000405"
                                                        ),
                                                        "track_id": (
                                                            "0199a000-0000-7000-"
                                                            "8000-000000000103"
                                                        ),
                                                    },
                                                ],
                                            }
                                        ],
                                    }
                                ],
                                "tracks": [
                                    {
                                        "id": ("0199a000-0000-7000-8000-000000000101"),
                                        "code": "mathematics",
                                        "name": "ریاضی",
                                    },
                                    {
                                        "id": ("0199a000-0000-7000-8000-000000000102"),
                                        "code": "experimental_sciences",
                                        "name": "تجربی",
                                    },
                                    {
                                        "id": ("0199a000-0000-7000-8000-000000000103"),
                                        "code": "humanities",
                                        "name": "انسانی",
                                    },
                                ],
                            },
                        }
                    }
                }
            },
        },
        status.HTTP_304_NOT_MODIFIED: {
            "description": "Academic structure unchanged; response has no body.",
            "headers": {
                "ETag": {
                    "description": "Current academic dataset version tag.",
                    "schema": {
                        "type": "string",
                        "example": '"academic-structure-v3"',
                    },
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
    },
)
async def get_academic_structure(
    response: Response,
    query: Annotated[
        application.LearningDirectoryQueryService,
        Depends(dependencies.get_learning_directory_query_service),
    ],
    if_none_match: Annotated[
        str | None,
        Header(
            description=(
                "Previously received academic-structure ETag. Weak tags, multiple "
                "comma-separated tags, and * are accepted. A match returns 304."
            ),
            examples=['"academic-structure-v3"'],
        ),
    ] = None,
) -> dtos.AcademicStructureOut | Response:
    known_versions, match_any_version = _conditional_versions(
        if_none_match, dataset="academic_structure"
    )
    result = await query.read_academic_structure(
        known_versions=known_versions, match_any_version=match_any_version
    )
    headers = _headers("academic_structure", result.version)
    if result.not_modified:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    response.headers.update(headers)
    assert result.items is not None
    structure = result.items[0]

    return dtos.AcademicStructureOut(
        manifest_revision=structure.manifest_revision,
        stages=tuple(
            dtos.EducationStageOut(
                id=stage.stage_id,
                code=stage.code,
                name=stage.name,
                grades=tuple(
                    dtos.GradeOut(
                        id=grade.grade_id,
                        code=grade.code,
                        name=grade.name,
                        ordinal=grade.ordinal,
                        curricula=tuple(
                            dtos.CurriculumOptionOut(
                                id=curriculum.curriculum_id,
                                track_id=curriculum.track_id,
                            )
                            for curriculum in grade.curricula
                        ),
                    )
                    for grade in stage.grades
                ),
            )
            for stage in structure.stages
        ),
        tracks=tuple(
            dtos.AcademicTrackOut(id=track.track_id, code=track.code, name=track.name)
            for track in structure.tracks
        ),
    )


@router.get(
    "/curricula/{curriculum_id}/catalog-items",
    status_code=status.HTTP_200_OK,
    response_model=list[dtos.CatalogItemOut],
    response_description="Curriculum-relevant active catalog items retrieved.",
    summary="Get curriculum catalog items",
    responses={
        **documented_errors(
            {status.HTTP_404_NOT_FOUND: "The curriculum does not exist."}
        ),
        status.HTTP_200_OK: {
            "description": "Curriculum-relevant active catalog items retrieved.",
            "headers": {
                "ETag": {
                    "description": (
                        "Strong validator containing both the catalog and academic "
                        "dataset versions because either can change this result."
                    ),
                    "schema": {
                        "type": "string",
                        "example": '"catalog-items-v4-academic-v3"',
                    },
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
            "content": {
                "application/json": {
                    "examples": {
                        "flat_hierarchy": {
                            "summary": "Representative flat curriculum catalog",
                            "description": (
                                "Use id and parent_id to construct the tree. An empty "
                                "array means the curriculum has no catalog association."
                            ),
                            "value": [
                                {
                                    "id": "01a03939-58c4-7305-9dba-dea380ee961d",
                                    "parent_id": None,
                                    "name": "ریاضی",
                                    "item_type": "subject",
                                },
                                {
                                    "id": "01a03939-58c5-79f6-abcf-c421d7291dff",
                                    "parent_id": (
                                        "01a03939-58c4-7305-9dba-dea380ee961d"
                                    ),
                                    "name": "ریاضی یازدهم",
                                    "item_type": "course",
                                },
                                {
                                    "id": "01a03939-58c6-7759-90e6-3bc11fb7bebc",
                                    "parent_id": (
                                        "01a03939-58c5-79f6-abcf-c421d7291dff"
                                    ),
                                    "name": "تابع",
                                    "item_type": "section",
                                },
                            ],
                        }
                    }
                }
            },
        },
        status.HTTP_304_NOT_MODIFIED: {
            "description": (
                "Curriculum catalog items unchanged; response has no body."
            ),
            "headers": {
                "ETag": {
                    "description": (
                        "Current combined catalog and academic dataset version tag."
                    ),
                    "schema": {
                        "type": "string",
                        "example": '"catalog-items-v4-academic-v3"',
                    },
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
    },
)
async def get_curriculum_catalog_items(
    curriculum_id: Annotated[
        domain.CurriculumId,
        Path(
            description=(
                "Stable curriculum identifier returned in academic-structure grade "
                "curricula. Retired curricula remain resolvable for existing users."
            ),
            examples=["0199a000-0000-7000-8000-000000000403"],
        ),
    ],
    response: Response,
    query: Annotated[
        application.LearningDirectoryQueryService,
        Depends(dependencies.get_learning_directory_query_service),
    ],
    if_none_match: Annotated[
        str | None,
        Header(
            description=(
                "Previously received combined catalog/academic ETag. Weak tags, "
                "multiple comma-separated tags, and * are accepted. A match returns "
                "304."
            ),
            examples=['"catalog-items-v4-academic-v3"'],
        ),
    ] = None,
) -> list[dtos.CatalogItemOut] | Response:
    known_versions, match_any_version = _curriculum_catalog_versions(if_none_match)
    result = await query.read_curriculum_catalog_items(
        curriculum_id,
        known_versions=known_versions,
        match_any_version=match_any_version,
    )
    if result is None:
        raise AppBaseException(
            message="curriculum not found",
            success=False,
            status_code=status.HTTP_404_NOT_FOUND,
        )
    headers = _curriculum_catalog_headers(
        result.catalog_version, result.academic_version
    )
    if result.not_modified:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    response.headers.update(headers)
    assert result.items is not None

    return [
        dtos.CatalogItemOut(
            id=item.item_id,
            parent_id=item.parent_id,
            name=item.name,
            item_type=item.item_type,
        )
        for item in result.items
    ]


@router.get(
    "/catalog-items",
    status_code=status.HTTP_200_OK,
    response_model=list[dtos.CatalogItemOut],
    response_description="Active catalog items retrieved.",
    responses={
        **documented_errors({}),
        status.HTTP_200_OK: {
            "description": "Active catalog items retrieved.",
            "headers": {
                "ETag": {
                    "description": "Current catalog-item dataset version tag.",
                    "schema": {"type": "string", "example": '"catalog-items-v3"'},
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
        status.HTTP_304_NOT_MODIFIED: {
            "description": "Catalog items unchanged; response has no body.",
            "headers": {
                "ETag": {
                    "description": "Current catalog-item dataset version tag.",
                    "schema": {"type": "string", "example": '"catalog-items-v3"'},
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
    },
)
async def get_catalog_items(
    response: Response,
    query: Annotated[
        application.LearningDirectoryQueryService,
        Depends(dependencies.get_learning_directory_query_service),
    ],
    if_none_match: Annotated[str | None, Header()] = None,
) -> list[dtos.CatalogItemOut] | Response:
    known_versions, match_any_version = _conditional_versions(
        if_none_match, dataset="catalog_items"
    )
    result = await query.read_catalog_items(
        known_versions=known_versions, match_any_version=match_any_version
    )
    headers = _headers("catalog_items", result.version)
    if result.not_modified:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)

    response.headers.update(headers)
    assert result.items is not None

    return [
        dtos.CatalogItemOut(
            id=item.item_id,
            parent_id=item.parent_id,
            name=item.name,
            item_type=item.item_type,
        )
        for item in result.items
    ]


@router.get(
    "/instructors",
    status_code=status.HTTP_200_OK,
    response_model=list[dtos.InstructorOut],
    response_description="Active instructors retrieved.",
    responses={
        **documented_errors({}),
        status.HTTP_200_OK: {
            "description": "Active instructors retrieved.",
            "headers": {
                "ETag": {
                    "description": "Current instructor dataset version tag.",
                    "schema": {"type": "string", "example": '"instructors-v3"'},
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
        status.HTTP_304_NOT_MODIFIED: {
            "description": "Instructors unchanged; response has no body.",
            "headers": {
                "ETag": {
                    "description": "Current instructor dataset version tag.",
                    "schema": {"type": "string", "example": '"instructors-v3"'},
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
    },
)
async def get_instructors(
    response: Response,
    query: Annotated[
        application.LearningDirectoryQueryService,
        Depends(dependencies.get_learning_directory_query_service),
    ],
    if_none_match: Annotated[str | None, Header()] = None,
) -> list[dtos.InstructorOut] | Response:
    known_versions, match_any_version = _conditional_versions(
        if_none_match, dataset="instructors"
    )
    result = await query.read_instructors(
        known_versions=known_versions, match_any_version=match_any_version
    )
    headers = _headers("instructors", result.version)
    if result.not_modified:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)

    response.headers.update(headers)
    assert result.items is not None

    return [
        dtos.InstructorOut(
            id=item.instructor_id,
            name=item.name,
            catalog_ids=item.catalog_ids,
        )
        for item in result.items
    ]


@router.get(
    "/resources",
    status_code=status.HTTP_200_OK,
    response_model=list[dtos.ResourceOut],
    response_description="Active resources retrieved.",
    responses={
        **documented_errors({}),
        status.HTTP_200_OK: {
            "description": "Active resources retrieved.",
            "headers": {
                "ETag": {
                    "description": "Current resource dataset version tag.",
                    "schema": {"type": "string", "example": '"resources-v3"'},
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
        status.HTTP_304_NOT_MODIFIED: {
            "description": "Resources unchanged; response has no body.",
            "headers": {
                "ETag": {
                    "description": "Current resource dataset version tag.",
                    "schema": {"type": "string", "example": '"resources-v3"'},
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
    },
)
async def get_resources(
    response: Response,
    query: Annotated[
        application.LearningDirectoryQueryService,
        Depends(dependencies.get_learning_directory_query_service),
    ],
    if_none_match: Annotated[str | None, Header()] = None,
) -> list[dtos.ResourceOut] | Response:
    known_versions, match_any_version = _conditional_versions(
        if_none_match, dataset="resources"
    )
    result = await query.read_resources(
        known_versions=known_versions, match_any_version=match_any_version
    )
    headers = _headers("resources", result.version)
    if result.not_modified:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)

    response.headers.update(headers)
    assert result.items is not None
    return [
        dtos.ResourceOut(id=item.resource_id, name=item.name) for item in result.items
    ]
