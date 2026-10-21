from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, status

from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/gamification", tags=["gamification"])


def _raise_http(error: Exception) -> NoReturn:
    # [v2] Rest & Recovery for streak - disabled for MVP
    # if isinstance(error, domain.RecoveryChallengeNotFound):
    #     code = status.HTTP_404_NOT_FOUND
    # elif isinstance(
    #     error,
    #     (
    #         domain.InvalidGamificationState,
    #         domain.PlannedRestNotAllowed,
    #         domain.RecoveryChallengeNotAllowed,
    #         ValueError,
    #     ),
    # ):
    if isinstance(
        error,
        (
            domain.InvalidGamificationState,
            domain.RoleActionNotAllowed,
            ValueError,
        ),
    ):
        code = status.HTTP_409_CONFLICT

    else:
        raise error
    raise AppBaseException(
        message=str(error), success=False, status_code=code
    ) from error


def _profile_out(view: application.ProfileView) -> dtos.ProfileOut:
    return dtos.ProfileOut.model_validate(view, from_attributes=True)


@router.get(
    "/me",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ProfileOut],
    response_description="Current gamification profile retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_409_CONFLICT: "The gamification profile is unavailable or invalid.",
        },
        validation=False,
    ),
)
async def get_my_profile(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.GamificationQueryService,
        Depends(dependencies.get_gamification_query_service),
    ],
) -> HTTPResponse[dtos.ProfileOut]:
    try:
        view = await service.get_profile(user_id=domain.UserId(identity.user_id))

    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Gamification profile retrieved.",
        data=_profile_out(view),
    )


@router.get(
    "/me/xp",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.XPProgressOut],
    response_description="Current XP progress retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_409_CONFLICT: "The gamification profile is unavailable or invalid.",
        },
        validation=False,
    ),
)
async def get_my_xp_progress(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.GamificationQueryService,
        Depends(dependencies.get_gamification_query_service),
    ],
) -> HTTPResponse[dtos.XPProgressOut]:
    try:
        progress = await service.get_xp_progress(
            user_id=domain.UserId(identity.user_id)
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="XP progress retrieved.",
        data=dtos.XPProgressOut.model_validate(progress, from_attributes=True),
    )


# [v2] Rest & Recovery for streak - disabled for MVP
# @router.post(
#     "/rests",
#     status_code=status.HTTP_201_CREATED,
#     response_model=HTTPResponse[dtos.BookRestOut],
#     response_description="Planned rest scheduled.",
#     responses=documented_errors(
#         {
#             status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
#             status.HTTP_409_CONFLICT: "The planned rest violates a gamification rule.",
#         }
#     ),
# )
# async def book_rest(
#     payload: dtos.BookRestIn,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.GamificationService,
#         Depends(dependencies.get_gamification_service),
#     ],
# ) -> HTTPResponse[dtos.BookRestOut]:
#     try:
#         rest_id = await service.schedule_rest(
#             user_id=domain.UserId(identity.user_id),
#             start_date=payload.start_date,
#             end_date=payload.end_date,
#         )
#     except Exception as error:
#         _raise_http(error)
#
#     return HTTPResponse(
#         success=True,
#         message="Planned rest scheduled.",
#         data=dtos.BookRestOut(rest_id=rest_id),
#     )
#
#
# @router.post(
#     "/recovery-challenges/{challenge_id}/accept",
#     status_code=status.HTTP_200_OK,
#     response_model=HTTPResponse[None],
#     response_description="Recovery challenge accepted.",
#     responses=documented_errors(
#         {
#             status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
#             status.HTTP_404_NOT_FOUND: "The recovery challenge was not found.",
#             status.HTTP_409_CONFLICT: "The recovery challenge cannot be accepted.",
#         }
#     ),
# )
# async def accept_recovery(
#     challenge_id: domain.RecoveryChallengeId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.GamificationService,
#         Depends(dependencies.get_gamification_service),
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.accept_recovery(
#             user_id=domain.UserId(identity.user_id), challenge_id=challenge_id
#         )
#     except Exception as error:
#         _raise_http(error)
#
#     return HTTPResponse(
#         success=True,
#         message="Streak recovery challenge accepted.",
#         data=None,
#     )
