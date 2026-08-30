from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/ranking", tags=["ranking"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, application.RankingAccessDenied):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error, (application.RankingRoomNotFound, application.LeaderboardNotFound)
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(error, ValueError):
        code = status.HTTP_400_BAD_REQUEST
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


@router.get(
    "/rooms/{room_id}/leaderboards/overall-study-time",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.LeaderboardPageOut],
    response_description="Overall study-time leaderboard page retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot view this leaderboard.",
            status.HTTP_404_NOT_FOUND: "The room or leaderboard was not found.",
        }
    ),
)
async def overall_study_time(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.RankingQueryService,
        Depends(dependencies.get_ranking_query_service),
    ],
    period: domain.LeaderboardPeriod = domain.LeaderboardPeriod.WEEKLY,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.LeaderboardPageOut]:
    try:
        page = await query.overall_study_time(
            _actor(identity),
            room_id=room_id,
            period=period,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Overall study-time leaderboard retrieved.",
        data=dtos.LeaderboardPageOut.model_validate(page, from_attributes=True),
    )


@router.get(
    "/rooms/{room_id}/leaderboards/consistency",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.LeaderboardPageOut],
    response_description="Consistency leaderboard page retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot view this leaderboard.",
            status.HTTP_404_NOT_FOUND: "The room or leaderboard was not found.",
        }
    ),
)
async def consistency(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.RankingQueryService,
        Depends(dependencies.get_ranking_query_service),
    ],
    period: domain.LeaderboardPeriod = domain.LeaderboardPeriod.WEEKLY,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.LeaderboardPageOut]:
    try:
        page = await query.consistency(
            _actor(identity),
            room_id=room_id,
            period=period,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Consistency leaderboard retrieved.",
        data=dtos.LeaderboardPageOut.model_validate(page, from_attributes=True),
    )
