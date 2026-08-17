from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import AppBaseException, HTTPResponse
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/taxonomy/categories", tags=["taxonomy"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, (domain.InvalidCategoryName, ValueError)):
        code = status.HTTP_400_BAD_REQUEST

    elif isinstance(error, application.TaxonomyAccessDenied):
        code = status.HTTP_403_FORBIDDEN

    elif isinstance(error, application.CategoryNotFound):
        code = status.HTTP_404_NOT_FOUND

    elif isinstance(
        error, (application.DuplicateCategoryName, domain.CategoryArchivedError)
    ):
        code = status.HTTP_409_CONFLICT

    else:
        raise error

    raise AppBaseException(
        message=str(error), success=False, status_code=code
    ) from error


def _actor(identity: TokenIdentity) -> application.ActorContext:
    return application.ActorContext(
        user_id=domain.UserId(identity.user_id),
        is_platform_admin=identity.role.value == "admin",
    )


def _category_out(view: application.CategoryView) -> dtos.CategoryOut:
    return dtos.CategoryOut.model_validate(view, from_attributes=True)


@router.get("")
async def list_categories(
    query: Annotated[
        application.CategoryQueryService,
        Depends(dependencies.get_category_query_service),
    ],
    parent_id: domain.CategoryId | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.CategoryPageOut]:
    try:
        page = await query.list_children(
            parent_id=parent_id,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Categories retrieved.",
        data=dtos.CategoryPageOut(
            items=tuple(_category_out(view) for view in page.items),
            next_cursor=page.next_cursor,
        ),
    )


@router.get("/{category_id}")
async def get_category(
    category_id: domain.CategoryId,
    query: Annotated[
        application.CategoryQueryService,
        Depends(dependencies.get_category_query_service),
    ],
) -> HTTPResponse[dtos.CategoryOut]:
    try:
        view = await query.get(domain.CategoryId(category_id))
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Category retrieved.",
        data=_category_out(view),
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_category(
    payload: dtos.CreateCategoryIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CategoryService, Depends(dependencies.get_category_service)
    ],
) -> HTTPResponse[dtos.CreateCategoryOut]:
    try:
        category_id = await service.create(
            _actor(identity),
            application.CreateCategoryCommand(
                name=payload.name, parent_id=payload.parent_id
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Category created.",
        data=dtos.CreateCategoryOut(category_id=category_id),
    )


@router.patch("/{category_id}")
async def rename_category(
    category_id: domain.CategoryId,
    payload: dtos.RenameCategoryIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CategoryService, Depends(dependencies.get_category_service)
    ],
) -> HTTPResponse[None]:
    try:
        await service.rename(
            _actor(identity),
            application.RenameCategoryCommand(
                category_id=category_id, name=payload.name
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(success=True, message="Category renamed.", data=None)


@router.post("/{category_id}/archive")
async def archive_category(
    category_id: domain.CategoryId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CategoryService, Depends(dependencies.get_category_service)
    ],
) -> HTTPResponse[dtos.ArchiveCategoryOut]:
    try:
        archived_count = await service.archive_subtree(_actor(identity), category_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Category subtree archived.",
        data=dtos.ArchiveCategoryOut(archived_count=archived_count),
    )
