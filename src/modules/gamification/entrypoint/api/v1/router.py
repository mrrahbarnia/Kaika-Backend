from datetime import date
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/gamification", tags=["gamification"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, domain.CounselorStreakNotAvailable):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(error, domain.InvalidDateRange):
        code = status.HTTP_422_UNPROCESSABLE_CONTENT
    elif isinstance(error, domain.InvalidGamificationState):
        if "not found" in str(error).lower():
            code = status.HTTP_404_NOT_FOUND
        else:
            code = status.HTTP_409_CONFLICT
    elif isinstance(
        error,
        (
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


def _require_student(identity: TokenIdentity) -> None:
    if identity.role is not identity_domain.PlatformRole.USER:
        _raise_http(domain.CounselorStreakNotAvailable())


_PROGRESS_ERRORS = documented_errors(
    {
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_404_NOT_FOUND: "The gamification profile was not found.",
        status.HTTP_409_CONFLICT: "The gamification profile is unavailable or invalid.",
    },
    validation=False,
)

_MY_STREAK_ERRORS = documented_errors(
    {
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_403_FORBIDDEN: "Streak information is only available for students.",
        status.HTTP_404_NOT_FOUND: "The gamification profile was not found.",
        status.HTTP_409_CONFLICT: "The gamification profile is unavailable or invalid.",
        status.HTTP_422_UNPROCESSABLE_CONTENT: "The date range exceeds 31 days or from_date is after to_date.",
    },
    validation=False,
)

_USER_STREAK_ERRORS = documented_errors(
    {
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_404_NOT_FOUND: "The gamification profile was not found.",
        status.HTTP_409_CONFLICT: "The gamification profile is unavailable or invalid.",
        status.HTTP_422_UNPROCESSABLE_CONTENT: "The date range exceeds 31 days or from_date is after to_date.",
    },
    validation=False,
)

_ACHIEVEMENT_ERRORS = documented_errors(
    {
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_404_NOT_FOUND: "The gamification profile was not found.",
        status.HTTP_409_CONFLICT: "The gamification profile is unavailable or invalid.",
    },
    validation=False,
)


_PROGRESS_ENDPOINT_DESCRIPTION = """
Retrieves gamification progression details for the authenticated caller.

### Field Availability by User Role:
| Field | Student | Counselor | Description |
|---|---|---|---|
| `current_level` | **integer** | **integer** | Current level (starts at 1) |
| `current_xp` | **integer** | **integer** | Current accumulated public XP (rounded) |
| `next_level` | **integer** / `null` | **integer** / `null` | Next level (`null` at max level) |
| `required_xp_for_next_level` | **integer** / `null` | **integer** / `null` | Cumulative XP needed for next level (`null` at max level) |
| `current_streak_days` | **integer** | `null` | Current active streak in consecutive days (Student only) |
| `longest_streak_days` | **integer** | `null` | All-time highest streak record in days (Student only) |
| `remained_frozen_days` | **integer** | `null` | Remaining frozen days balance (Student only) |
| `current_student_count` | `null` | **integer** | Current active assigned students (Counselor only) |
| `peak_student_count` | `null` | **integer** | All-time highest concurrent active student record (Counselor only) |
| `registered_at` | `null` | **string (ISO 8601)** | Registration timestamp in UTC (Counselor only) |

> **Note**: Inapplicable fields for a role are returned as `null` in the JSON response.
"""

_USER_PROGRESS_ENDPOINT_DESCRIPTION = """
Retrieves gamification progression details for a specified target user, including their platform `role`.

### Field Availability by Target User Role:
| Field | Student | Counselor | Description |
|---|---|---|---|
| `role` | `"student"` | `"counselor"` | Target user's platform role |
| `current_level` | **integer** | **integer** | Current level (starts at 1) |
| `current_xp` | **integer** | **integer** | Current accumulated public XP (rounded) |
| `next_level` | **integer** / `null` | **integer** / `null` | Next level (`null` at max level) |
| `required_xp_for_next_level` | **integer** / `null` | **integer** / `null` | Cumulative XP needed for next level (`null` at max level) |
| `current_streak_days` | **integer** | `null` | Current active streak in consecutive days (Student only) |
| `longest_streak_days` | **integer** | `null` | All-time highest streak record in days (Student only) |
| `remained_frozen_days` | **integer** | `null` | Remaining frozen days balance (Student only) |
| `current_student_count` | `null` | **integer** | Current active assigned students (Counselor only) |
| `peak_student_count` | `null` | **integer** | All-time highest concurrent active student record (Counselor only) |
| `registered_at` | `null` | **string (ISO 8601)** | Registration timestamp in UTC (Counselor only) |

> **Note**: Inapplicable fields for a role are returned as `null` in the JSON response.
"""


@router.get(
    "/me/progress",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ProgressOut],
    description=_PROGRESS_ENDPOINT_DESCRIPTION,
    response_model_exclude_none=True,
    response_description="Current user gamification progress retrieved.",
    responses=_PROGRESS_ERRORS,
)
async def get_my_progress(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.GamificationQueryService,
        Depends(dependencies.get_gamification_query_service),
    ],
) -> HTTPResponse[dtos.ProgressOut]:
    """Retrieve current user gamification progression details."""
    try:
        view = await service.get_progress(
            user_id=domain.UserId(identity.user_id), include_role=False
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Gamification progress retrieved.",
        data=dtos.ProgressOut.model_validate(view, from_attributes=True),
    )


@router.get(
    "/users/{user_id}/progress",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.UserProgressOut],
    description=_USER_PROGRESS_ENDPOINT_DESCRIPTION,
    response_model_exclude_none=True,
    response_description="Target user gamification progress retrieved.",
    responses=_PROGRESS_ERRORS,
)
async def get_user_progress(
    user_id: domain.UserId,
    _: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.GamificationQueryService,
        Depends(dependencies.get_gamification_query_service),
    ],
) -> HTTPResponse[dtos.UserProgressOut]:
    """Retrieve target user gamification progression details by user ID."""
    try:
        view = await service.get_progress(user_id=user_id, include_role=True)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Gamification progress retrieved.",
        data=dtos.UserProgressOut.model_validate(view, from_attributes=True),
    )


@router.get(
    "/me/streaks",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.StreakDaysOut],
    response_description="Current user streak statuses for date range retrieved.",
    responses=_MY_STREAK_ERRORS,
)
async def get_my_streaks(
    from_date: Annotated[
        date,
        Query(description="Start Gregorian calendar date interpreted in Asia/Tehran."),
    ],
    to_date: Annotated[
        date,
        Query(description="End Gregorian calendar date interpreted in Asia/Tehran."),
    ],
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.GamificationQueryService,
        Depends(dependencies.get_gamification_query_service),
    ],
) -> HTTPResponse[dtos.StreakDaysOut]:
    _require_student(identity)
    try:
        days = await service.get_streak_days(
            user_id=domain.UserId(identity.user_id),
            from_date=from_date,
            to_date=to_date,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Streak statuses retrieved.",
        data=dtos.StreakDaysOut(
            days=[
                dtos.StreakDayItemOut(date=item.date, status=item.status)
                for item in days
            ]
        ),
    )


@router.get(
    "/users/{user_id}/streaks",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.StreakDaysOut],
    response_description="Target user streak statuses for date range retrieved.",
    responses=_USER_STREAK_ERRORS,
)
async def get_user_streaks(
    user_id: domain.UserId,
    from_date: Annotated[
        date,
        Query(description="Start Gregorian calendar date interpreted in Asia/Tehran."),
    ],
    to_date: Annotated[
        date,
        Query(description="End Gregorian calendar date interpreted in Asia/Tehran."),
    ],
    _: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.GamificationQueryService,
        Depends(dependencies.get_gamification_query_service),
    ],
) -> HTTPResponse[dtos.StreakDaysOut]:
    try:
        days = await service.get_streak_days(
            user_id=user_id,
            from_date=from_date,
            to_date=to_date,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Streak statuses retrieved.",
        data=dtos.StreakDaysOut(
            days=[
                dtos.StreakDayItemOut(date=item.date, status=item.status)
                for item in days
            ]
        ),
    )


@router.get(
    "/me/achievements",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.AchievementsOut],
    response_description="Current user achievements retrieved.",
    responses=_ACHIEVEMENT_ERRORS,
)
async def get_my_achievements(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.GamificationQueryService,
        Depends(dependencies.get_gamification_query_service),
    ],
) -> HTTPResponse[dtos.AchievementsOut]:
    try:
        view = await service.get_achievements(
            user_id=domain.UserId(identity.user_id), include_role=False
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Achievements retrieved.",
        data=dtos.AchievementsOut.model_validate(view, from_attributes=True),
    )


@router.get(
    "/users/{user_id}/achievements",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.UserAchievementsOut],
    response_description="Target user achievements retrieved.",
    responses=_ACHIEVEMENT_ERRORS,
)
async def get_user_achievements(
    user_id: domain.UserId,
    _: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.GamificationQueryService,
        Depends(dependencies.get_gamification_query_service),
    ],
) -> HTTPResponse[dtos.UserAchievementsOut]:
    try:
        view = await service.get_achievements(user_id=user_id, include_role=True)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Achievements retrieved.",
        data=dtos.UserAchievementsOut.model_validate(view, from_attributes=True),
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
