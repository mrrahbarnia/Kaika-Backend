import re
from typing import Annotated, Literal, TypedDict

from fastapi import APIRouter, Depends, Header, Response, status

from src.shared.entrypoint import documented_errors

from .... import application
from . import dependencies, dtos

router = APIRouter(prefix="/v1/learning-directory", tags=["learning-directory"])


class EtagPatternsDictType(TypedDict):
    catalog_items: re.Pattern[str]
    instructors: re.Pattern[str]
    resources: re.Pattern[str]


_ETAG_PATTERNS: EtagPatternsDictType = {
    "catalog_items": re.compile(r'(?:W/)?"catalog-items-v(?P<version>\d+)"'),
    "instructors": re.compile(r'(?:W/)?"instructors-v(?P<version>\d+)"'),
    "resources": re.compile(r'(?:W/)?"resources-v(?P<version>\d+)"'),
}


def _etag(
    dataset: Literal["catalog_items", "instructors", "resources"], version: int
) -> str:
    name = dataset.replace("_", "-")
    return f'"{name}-v{version}"'



def _conditional_versions(
    if_none_match: str | None,
    *,
    dataset: Literal["catalog_items", "instructors", "resources"],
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
    dataset: Literal["catalog_items", "instructors", "resources"], version: int
) -> dict[str, str]:
    return {"ETag": _etag(dataset, version), "Cache-Control": "no-cache"}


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
