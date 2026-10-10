from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import (
    get_optional_token_payload,
    get_token_payload,
)

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/feedback", tags=["feedback"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, (domain.InvalidFeedback, ValueError)):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.FeedbackAccessDenied):
        code = status.HTTP_403_FORBIDDEN
    else:
        raise error
    raise AppBaseException(
        message=str(error), success=False, status_code=code
    ) from error


def _require_admin(identity: TokenIdentity) -> None:
    if identity.role is not identity_domain.PlatformRole.ADMIN:
        _raise_http(application.FeedbackAccessDenied())


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.FeedbackOut],
    response_description="Feedback submission created.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The supplied access token is invalid.",
        }
    ),
)
async def create_feedback(
    payload: dtos.CreateFeedbackIn,
    identity: Annotated[TokenIdentity | None, Depends(get_optional_token_payload)],
    service: Annotated[application.FeedbackService, Depends(dependencies.get_service)],
) -> HTTPResponse[dtos.FeedbackOut]:
    try:
        feedback = await service.create(
            application.CreateFeedbackCommand(
                text=payload.text,
                user_id=(
                    domain.FeedbackUserId(identity.user_id)
                    if identity is not None
                    else None
                ),
            )
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.FeedbackOut](
        success=True,
        message="Feedback submitted.",
        data=dtos.FeedbackOut.model_validate(feedback, from_attributes=True),
    )


@router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.FeedbackPageOut],
    response_description="Feedback submissions retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A platform administrator is required.",
        }
    ),
)
async def list_feedback(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.FeedbackQueryService,
        Depends(dependencies.get_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.FeedbackPageOut]:
    _require_admin(identity)
    try:
        page = await query.list_feedback(cursor=cursor, limit=limit)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.FeedbackPageOut](
        success=True,
        message="Feedback submissions retrieved.",
        data=dtos.FeedbackPageOut.model_validate(page, from_attributes=True),
    )
