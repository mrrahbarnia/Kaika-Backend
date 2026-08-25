import re
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, status

from src.shared.entrypoint import documented_errors

from .... import application
from . import dependencies, dtos

router = APIRouter(prefix="/v1/learning-catalog", tags=["learning-catalog"])


def _etag(version: int) -> str:
    return f'"catalog-v{version}"'


_CATALOG_ETAG = re.compile(r'(?:W/)?"catalog-v(?P<version>\d+)"')


def _conditional_versions(if_none_match: str | None) -> tuple[frozenset[int], bool]:
    if if_none_match is None:
        return frozenset(), False
    versions: set[int] = set()
    for candidate in if_none_match.split(","):
        normalized = candidate.strip()
        if normalized == "*":
            return frozenset(), True
        match = _CATALOG_ETAG.fullmatch(normalized)
        if match is not None:
            versions.add(int(match.group("version")))
    return frozenset(versions), False


@router.get(
    "",
    response_model=list[dtos.CatalogItemOut],
    response_description="Active learning catalog retrieved.",
    responses={
        **documented_errors({}),
        status.HTTP_304_NOT_MODIFIED: {
            "description": "Catalog unchanged; response has no body.",
            "headers": {
                "ETag": {
                    "description": "Current catalog version tag.",
                    "schema": {"type": "string", "example": '"catalog-v3"'},
                },
                "Cache-Control": {
                    "description": "Requires clients to revalidate cached data.",
                    "schema": {"type": "string", "example": "no-cache"},
                },
            },
        },
    },
)
async def get_learning_catalog(
    response: Response,
    query: Annotated[
        application.LearningCatalogQueryService,
        Depends(dependencies.get_learning_catalog_query_service),
    ],
    if_none_match: Annotated[str | None, Header()] = None,
) -> list[dtos.CatalogItemOut] | Response:
    known_versions, match_any_version = _conditional_versions(if_none_match)
    result = await query.read(
        known_versions=known_versions,
        match_any_version=match_any_version,
    )
    current_etag = _etag(result.version)
    headers = {"ETag": current_etag, "Cache-Control": "no-cache"}
    if result.not_modified:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)

    response.headers.update(headers)
    assert result.items is not None
    return [
        dtos.CatalogItemOut(
            id=item.item_id,
            parent_id=item.parent_id,
            name=item.name,
        )
        for item in result.items
    ]
