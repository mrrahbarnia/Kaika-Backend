from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import (
    get_optional_token_payload,
    get_token_payload,
)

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


def _optional_actor(
    identity: TokenIdentity | None,
) -> application.ActorContext | None:
    return _actor(identity) if identity is not None else None


def _page_out(
    page: application.LeaderboardPageView,
    *,
    include_context: bool,
) -> dtos.LeaderboardPageOut:
    payload: dict[str, object] = {
        "timezone": page.timezone,
        "score_unit": page.score_unit,
        "week_start": page.week_start,
        "week_end": page.week_end,
        "calculated_at": page.calculated_at,
        "items": page.items,
        "previous_week_top": page.previous_week_top,
    }
    if include_context:
        payload["current_user_context"] = page.current_user_context
    return dtos.LeaderboardPageOut.model_validate(payload, from_attributes=True)


@router.get(
    "/rooms/{room_id}/leaderboards/overall-study-time",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.LeaderboardPageOut],
    response_model_exclude_unset=True,
    response_description="Overall study-time leaderboard page retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The optional access token is invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot view this leaderboard.",
            status.HTTP_404_NOT_FOUND: "The room or leaderboard was not found.",
        }
    ),
)
async def overall_study_time(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity | None, Depends(get_optional_token_payload)],
    query: Annotated[
        application.RankingQueryService,
        Depends(dependencies.get_ranking_query_service),
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.LeaderboardPageOut]:
    try:
        page = await query.overall_study_time(
            _optional_actor(identity),
            room_id=room_id,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Overall study-time leaderboard retrieved.",
        data=_page_out(page, include_context=identity is not None),
    )


@router.get(
    "/rooms/{room_id}/leaderboards/progression",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.LeaderboardPageOut],
    response_model_exclude_unset=True,
    response_description="Progression leaderboard page retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The optional access token is invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot view this leaderboard.",
            status.HTTP_404_NOT_FOUND: "The room or leaderboard was not found.",
        }
    ),
)
async def progression(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity | None, Depends(get_optional_token_payload)],
    query: Annotated[
        application.RankingQueryService,
        Depends(dependencies.get_ranking_query_service),
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.LeaderboardPageOut]:
    try:
        page = await query.progression(
            _optional_actor(identity),
            room_id=room_id,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Progression leaderboard retrieved.",
        data=_page_out(page, include_context=identity is not None),
    )


@router.get(
    "/rooms/{room_id}/leaderboards/progression/me",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.UserProgressionMetricsOut],
    response_model_exclude_unset=True,
    response_description="User progression comparison metrics retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot view this leaderboard.",
            status.HTTP_404_NOT_FOUND: "The room was not found.",
        }
    ),
)
async def my_progression_metrics(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.RankingQueryService,
        Depends(dependencies.get_ranking_query_service),
    ],
) -> HTTPResponse[dtos.UserProgressionMetricsOut]:
    try:
        metrics = await query.user_progression_metrics(
            _actor(identity),
            room_id=room_id,
        )
    except Exception as error:
        _raise_http(error)

    data = (
        dtos.UserProgressionMetricsOut(is_eligible=False)
        if not metrics.is_eligible
        else dtos.UserProgressionMetricsOut(
            is_eligible=True,
            current_study_time_seconds=metrics.current_study_time_seconds,
            previous_study_time_seconds=metrics.previous_study_time_seconds,
            current_consistent_days=metrics.current_consistent_days,
            previous_consistent_days=metrics.previous_consistent_days,
            progression_score=metrics.progression_score,
            calculated_at=metrics.calculated_at,
            current_week_start=metrics.current_week_start,
            previous_week_start=metrics.previous_week_start,
        )
    )

    return HTTPResponse(
        success=True,
        message="User progression comparison metrics retrieved.",
        data=data,
    )
