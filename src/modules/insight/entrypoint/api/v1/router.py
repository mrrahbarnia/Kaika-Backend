from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.shared.const import DomainError
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/insight", tags=["insight"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, (domain.InvalidPeriodWindowError, ValueError)):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(
        error,
        (
            application.InsightAdminAccessDenied,
            application.CounselorUnauthorized,
        ),
    ):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (
            application.GenerationRunNotFound,
            application.ReportNotFound,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        error,
        (
            domain.OverlappingGenerationPeriodError,
            DomainError,
        ),
    ):
        code = status.HTTP_409_CONFLICT
    else:
        raise error

    raise AppBaseException(
        message=str(error),
        success=False,
        status_code=code,
    ) from error


def _is_platform_admin(identity: TokenIdentity) -> bool:
    return identity.role is identity_domain.PlatformRole.ADMIN


@router.post(
    "/admin/reports/generate",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=HTTPResponse[dtos.InsightGenerationRunOut],
    response_description=(
        "Insight report generation run queued for asynchronous execution."
    ),
    summary="Trigger insight report generation for a date period (admin)",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: (
                "Period window is invalid (start date after end date, fewer than 3 "
                "inclusive days, or end date in the future)."
            ),
            status.HTTP_401_UNAUTHORIZED: (
                "Authentication credentials were not provided."
            ),
            status.HTTP_403_FORBIDDEN: (
                "Access denied. Only platform administrators can trigger insight "
                "report generation."
            ),
            status.HTTP_409_CONFLICT: (
                "Period overlaps with an existing non-failed insight generation run."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The request body is invalid.",
        }
    ),
)
async def request_insight_period_generation(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    payload: dtos.GenerateInsightPeriodIn,
    service: Annotated[
        application.InsightApiService,
        Depends(dependencies.get_insight_api_service),
    ],
) -> HTTPResponse[dtos.InsightGenerationRunOut]:
    try:
        view = await service.request_period_generation(
            application.RequestPeriodGenerationCommand(
                period_start_date=payload.period_start_date,
                period_end_date=payload.period_end_date,
                requested_by_user_id=domain.UserId(identity.user_id),
                is_platform_admin=_is_platform_admin(identity),
            )
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InsightGenerationRunOut](
        success=True,
        message="Insight report generation run queued.",
        data=dtos.InsightGenerationRunOut.from_view(view),
    )


@router.get(
    "/admin/reports/runs/{run_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InsightGenerationRunOut],
    response_description="Insight report generation run retrieved.",
    summary="Get insight report generation run status (admin)",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: (
                "Authentication credentials were not provided."
            ),
            status.HTTP_403_FORBIDDEN: (
                "Access denied. Only platform administrators can inspect insight "
                "generation runs."
            ),
            status.HTTP_404_NOT_FOUND: "Insight generation run was not found.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The path parameter is invalid.",
        }
    ),
)
async def get_insight_generation_run(
    run_id: UUID,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query_service: Annotated[
        application.InsightQueryService,
        Depends(dependencies.get_insight_query_service),
    ],
) -> HTTPResponse[dtos.InsightGenerationRunOut]:
    try:
        view = await query_service.get_generation_run(
            run_id=domain.GenerationRunId(run_id),
            is_platform_admin=_is_platform_admin(identity),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InsightGenerationRunOut](
        success=True,
        message="Insight report generation run retrieved.",
        data=dtos.InsightGenerationRunOut.from_view(view),
    )


@router.get(
    "/admin/reports/runs",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[list[dtos.InsightGenerationRunOut]],
    response_description="Insight report generation runs retrieved.",
    summary="List recent insight report generation runs (admin)",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: (
                "Authentication credentials were not provided."
            ),
            status.HTTP_403_FORBIDDEN: (
                "Access denied. Only platform administrators can list insight "
                "generation runs."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The query parameters are invalid.",
        }
    ),
)
async def list_insight_generation_runs(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query_service: Annotated[
        application.InsightQueryService,
        Depends(dependencies.get_insight_query_service),
    ],
    limit: Annotated[
        int,
        Query(
            ge=1,
            le=100,
            description="Maximum number of recent generation runs to return.",
        ),
    ] = 20,
) -> HTTPResponse[list[dtos.InsightGenerationRunOut]]:
    try:
        views = await query_service.list_generation_runs(
            is_platform_admin=_is_platform_admin(identity),
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[list[dtos.InsightGenerationRunOut]](
        success=True,
        message="Insight report generation runs retrieved.",
        data=[dtos.InsightGenerationRunOut.from_view(v) for v in views],
    )
