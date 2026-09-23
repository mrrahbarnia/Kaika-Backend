from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/notifications", tags=["notifications"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, (domain.InvalidNotification, ValueError)):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.NotificationsAccessDenied):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error, (application.NotificationNotFound, application.CampaignNotFound)
    ):
        code = status.HTTP_404_NOT_FOUND
    else:
        raise error
    raise AppBaseException(
        message=str(error), success=False, status_code=code
    ) from error


# def _require_admin(identity: TokenIdentity) -> None:
#     if identity.role is not identity_domain.PlatformRole.ADMIN:
#         _raise_http(application.NotificationsAccessDenied())


# @router.post(
#     "/campaigns",
#     status_code=status.HTTP_202_ACCEPTED,
#     response_model=HTTPResponse[dtos.CampaignOut],
#     response_description="Notification campaign accepted for delivery.",
#     responses=documented_errors(
#         {
#             status.HTTP_400_BAD_REQUEST: "The campaign data is invalid.",
#             status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
#             status.HTTP_403_FORBIDDEN: "A platform administrator is required.",
#         }
#     ),
# )
# async def create_campaign(
#     payload: dtos.CreateCampaignIn,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.NotificationService, Depends(dependencies.get_service)
#     ],
# ) -> HTTPResponse[dtos.CampaignOut]:
#     _require_admin(identity)
#     try:
#         campaign = await service.create_campaign(
#             application.CreateCampaignCommand(
#                 title=payload.title,
#                 body=payload.body,
#                 channels=frozenset(payload.channels),
#                 audience=application.AudienceSelector(
#                     kind=domain.AudienceKind(payload.audience.kind)
#                 ),
#             )
#         )
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Notification campaign accepted.",
#         data=dtos.CampaignOut.model_validate(campaign, from_attributes=True),
#     )


# @router.get(
#     "/campaigns/{campaign_id}",
#     status_code=status.HTTP_200_OK,
#     response_model=HTTPResponse[dtos.CampaignOut],
#     response_description="Notification campaign status retrieved.",
#     responses=documented_errors(
#         {
#             status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
#             status.HTTP_403_FORBIDDEN: "A platform administrator is required.",
#             status.HTTP_404_NOT_FOUND: "The campaign was not found.",
#         }
#     ),
# )
# async def get_campaign(
#     campaign_id: domain.CampaignId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.NotificationService, Depends(dependencies.get_service)
#     ],
# ) -> HTTPResponse[dtos.CampaignOut]:
#     _require_admin(identity)
#     try:
#         campaign = await service.get_campaign(campaign_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Notification campaign retrieved.",
#         data=dtos.CampaignOut.model_validate(campaign, from_attributes=True),
#     )


@router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.NotificationPageOut],
    response_description="In-app notifications retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_404_NOT_FOUND: "The active notification recipient was not found.",
        }
    ),
)
async def list_notifications(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.NotificationQueryService,
        Depends(dependencies.get_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    unread_only: Annotated[
        bool,
        Query(description="Return only notifications that have not been read."),
    ] = False,
) -> HTTPResponse[dtos.NotificationPageOut]:
    try:
        page = await query.list_notifications(
            domain.RecipientId(identity.user_id),
            cursor=cursor,
            limit=limit,
            unread_only=unread_only,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Notifications retrieved.",
        data=dtos.NotificationPageOut.model_validate(page, from_attributes=True),
    )


@router.post(
    "/{notification_id}/read",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.NotificationOut],
    response_description="Notification marked as read.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_404_NOT_FOUND: "The notification was not found.",
        }
    ),
)
async def mark_notification_read(
    notification_id: domain.NotificationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.NotificationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.NotificationOut]:
    try:
        notification = await service.mark_read(
            recipient_id=domain.RecipientId(identity.user_id),
            notification_id=notification_id,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Notification marked as read.",
        data=dtos.NotificationOut.model_validate(notification, from_attributes=True),
    )


@router.put(
    "/read-all",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="All visible notifications marked as read.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_404_NOT_FOUND: "The active notification recipient was not found.",
        },
        validation=False,
    ),
)
async def mark_all_notifications_read(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.NotificationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[None]:
    try:
        await service.mark_all_read(
            recipient_id=domain.RecipientId(identity.user_id),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="All notifications marked as read.",
        data=None,
    )


@router.get(
    "/{notification_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.NotificationOut],
    response_description="Notification detail retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_404_NOT_FOUND: "The notification was not found.",
        }
    ),
)
async def get_notification(
    notification_id: domain.NotificationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.NotificationQueryService,
        Depends(dependencies.get_query_service),
    ],
) -> HTTPResponse[dtos.NotificationOut]:
    try:
        notification = await query.get_notification(
            domain.RecipientId(identity.user_id), notification_id
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Notification retrieved.",
        data=dtos.NotificationOut.model_validate(notification, from_attributes=True),
    )
