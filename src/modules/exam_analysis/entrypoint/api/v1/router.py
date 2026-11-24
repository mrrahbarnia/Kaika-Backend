from datetime import date
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.exceptions import RequestValidationError

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.shared.const import DomainError
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/exam-analyses", tags=["exam-analyses"])


def _request_validation_error(
    parameter: str,
    value: str | list[str],
) -> RequestValidationError:
    return RequestValidationError(
        [
            {
                "type": "value_error",
                "loc": ("query", parameter),
                "msg": "Value error, invalid query parameter",
                "input": value,
                "ctx": {"error": ValueError("invalid query parameter")},
            }
        ]
    )


def _reject_legacy_date_bounds(request: Request) -> None:
    for parameter in ("exam_date_from", "exam_date_to"):
        if parameter in request.query_params:
            raise _request_validation_error(
                parameter,
                request.query_params.getlist(parameter),
            )


def _parse_periods(
    periods: list[str] | None,
) -> tuple[application.ExamDateRange, ...] | None:
    if periods is None:
        return None

    parsed: list[application.ExamDateRange] = []
    for index, value in enumerate(periods):
        parts = value.split(",")
        if len(parts) != 2:
            raise _request_validation_error(f"period.{index}", value)

        start_text, end_text = parts
        try:
            start_date = date.fromisoformat(start_text)
            end_date = date.fromisoformat(end_text)
        except ValueError as error:
            raise _request_validation_error(f"period.{index}", value) from error

        if start_date.isoformat() != start_text or end_date.isoformat() != end_text:
            raise _request_validation_error(f"period.{index}", value)

        parsed.append(
            application.ExamDateRange(
                start_date=start_date,
                end_date=end_date,
            )
        )

    return tuple(parsed)


def _raise_http(error: Exception) -> NoReturn:
    details = getattr(error, "details", None)
    if isinstance(
        error,
        (
            domain.InvalidExamSeason,
            domain.InvalidScheduledExam,
            domain.ScheduledExamSeasonInactive,
            domain.ScheduledExamNotYetAvailable,
            domain.SubjectNotInScheduledExam,
            domain.SectionNotInScheduledExam,
            domain.InvalidSubjectResult,
            domain.InvalidQuestionAnalysis,
            domain.TooManyQuestionAnalysesForResponseState,
            domain.ExamAnalysisIncomplete,
            domain.InvalidExamComparison,
            ValueError,
        ),
    ):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(
        error,
        (
            application.ExamAnalysisAccessDenied,
            domain.ScheduledExamCurriculumMismatch,
        ),
    ):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (
            application.ExamAnalysisNotFound,
            application.ExamSeasonNotFound,
            application.ScheduledExamNotFound,
            application.SubjectResultNotFound,
            application.ExamAnalysisReportNotFound,
            application.ExamAnalysisCatalogItemNotFound,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        error,
        (
            application.ExamAnalysisVersionConflict,
            domain.ExamAnalysisCannotBeModified,
            domain.ExamAnalysisDraftAlreadyExists,
            domain.ExamAnalysisAlreadyExistsForScheduledExam,
            domain.ExamAnalysisAlreadyCompleted,
            domain.ExamComparisonRequiresCompletedAnalyses,
            domain.ExamSeasonAlreadyExists,
            domain.ExamSeasonCannotBeDeleted,
            domain.ExamSeasonActivationConflict,
            domain.ScheduledExamAlreadyExists,
            domain.ScheduledExamImmutable,
            domain.ScheduledExamInUse,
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
        data=details,
    ) from error


def _actor(identity: TokenIdentity) -> application.ActorContext:
    return application.ActorContext(
        user_id=domain.UserId(identity.user_id),
        is_platform_admin=identity.role is identity_domain.PlatformRole.ADMIN,
        is_student=identity.role is identity_domain.PlatformRole.USER,
        is_counselor=identity.role is identity_domain.PlatformRole.COUNSELOR,
    )


def _to_subject_inputs(
    subjects: list[dtos.ScheduledExamSubjectIn],
) -> tuple[application.ScheduledExamSubjectInput, ...]:
    return tuple(
        application.ScheduledExamSubjectInput(
            subject_id=item.subject_id,
            total_questions=item.total_questions,
            display_order=item.display_order,
            section_ids=tuple(item.section_ids),
        )
        for item in subjects
    )


# ============================== Admin Exam Season Endpoints ==============================


@router.post(
    "/admin/exam-seasons",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.ExamSeasonOut],
    response_description="Exam season created.",
    summary="Create exam season (admin)",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "Exam season fields are invalid.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage exam seasons.",
            status.HTTP_409_CONFLICT: (
                "An exam season already exists for this kind and Jalali year, "
                "or a concurrent activation conflict occurred."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The request body is invalid.",
        }
    ),
)
async def create_exam_season(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    payload: dtos.CreateExamSeasonIn,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.ExamSeasonOut]:
    actor = _actor(identity)
    try:
        result = await service.create_exam_season(
            actor,
            application.CreateExamSeasonCommand(
                kind=payload.kind,
                jalali_year=payload.jalali_year,
                is_active=payload.is_active,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamSeasonOut](
        success=True,
        message="Exam season created.",
        data=dtos.ExamSeasonOut.model_validate(result, from_attributes=True),
    )


@router.get(
    "/admin/exam-seasons",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamSeasonListOut],
    response_description="Exam seasons retrieved.",
    summary="List exam seasons (admin)",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can list exam seasons.",
        }
    ),
)
async def list_exam_seasons(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.ExamSeasonListOut]:
    actor = _actor(identity)
    try:
        items = await query_service.list_exam_seasons(actor)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamSeasonListOut](
        success=True,
        message="Exam seasons retrieved.",
        data=dtos.ExamSeasonListOut(
            items=tuple(
                dtos.ExamSeasonOut.model_validate(item, from_attributes=True)
                for item in items
            )
        ),
    )


@router.post(
    "/admin/exam-seasons/{exam_season_id}/activate",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamSeasonOut],
    response_description="Exam season activated.",
    summary="Activate exam season (admin)",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage exam seasons.",
            status.HTTP_404_NOT_FOUND: "Exam season not found.",
            status.HTTP_409_CONFLICT: "Concurrent exam season activation conflict; please retry.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The path parameter is invalid.",
        }
    ),
)
async def activate_exam_season(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_season_id: domain.ExamSeasonId,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.ExamSeasonOut]:
    actor = _actor(identity)
    try:
        result = await service.activate_exam_season(
            actor,
            application.ActivateExamSeasonCommand(exam_season_id=exam_season_id),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamSeasonOut](
        success=True,
        message="Exam season activated.",
        data=dtos.ExamSeasonOut.model_validate(result, from_attributes=True),
    )


@router.delete(
    "/admin/exam-seasons/{exam_season_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Exam season deleted.",
    summary="Delete unused inactive exam season (admin)",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage exam seasons.",
            status.HTTP_404_NOT_FOUND: "Exam season not found.",
            status.HTTP_409_CONFLICT: (
                "Exam season is currently active or referenced by scheduled exams."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The path parameter is invalid.",
        }
    ),
)
async def delete_exam_season(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_season_id: domain.ExamSeasonId,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[None]:
    actor = _actor(identity)
    try:
        await service.delete_exam_season(
            actor,
            application.DeleteExamSeasonCommand(exam_season_id=exam_season_id),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[None](
        success=True,
        message="Exam season deleted.",
        data=None,
    )


# ============================== Admin Scheduled Exam Endpoints ==============================


@router.post(
    "/admin/scheduled-exams",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.ScheduledExamDetailOut],
    response_description="Scheduled exam created.",
    summary="Create scheduled exam (admin)",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "Scheduled exam fields, subjects, or sections are invalid.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage scheduled exams.",
            status.HTTP_404_NOT_FOUND: "Referenced exam season, curriculum, subject, or section was not found or is ineligible.",
            status.HTTP_409_CONFLICT: "A scheduled exam already exists for this provider, curriculum, and date.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The request body is invalid.",
        }
    ),
)
async def create_scheduled_exam(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    payload: dtos.CreateScheduledExamIn,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.ScheduledExamDetailOut]:
    actor = _actor(identity)
    try:
        result = await service.create_scheduled_exam(
            actor,
            application.CreateScheduledExamCommand(
                provider=payload.provider,
                curriculum_id=payload.curriculum_id,
                exam_season_id=payload.exam_season_id,
                exam_date=payload.exam_date,
                subjects=_to_subject_inputs(payload.subjects),
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ScheduledExamDetailOut](
        success=True,
        message="Scheduled exam created.",
        data=dtos.ScheduledExamDetailOut.model_validate(result, from_attributes=True),
    )


@router.get(
    "/admin/scheduled-exams",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ScheduledExamPageOut],
    response_description="Scheduled exams retrieved.",
    summary="List scheduled exams (admin)",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor or query parameters are invalid.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can list all scheduled exams.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The query parameters are invalid.",
        }
    ),
)
async def list_scheduled_exams(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
    provider: Annotated[
        domain.ExamProvider | None,
        Query(description="Optional exam provider filter (maze or ghalamchi)."),
    ] = None,
    curriculum_id: Annotated[
        domain.CurriculumId | None,
        Query(description="Optional Learning Directory curriculum identifier filter."),
    ] = None,
    exam_season_id: Annotated[
        domain.ExamSeasonId | None,
        Query(description="Optional exam season identifier filter."),
    ] = None,
    cursor: Annotated[
        str | None,
        Query(description="Opaque cursor for pagination from previous response."),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=100, description="Maximum number of scheduled exams to return."),
    ] = 20,
) -> HTTPResponse[dtos.ScheduledExamPageOut]:
    actor = _actor(identity)
    try:
        page = await query_service.list_scheduled_exams(
            actor,
            provider=provider,
            curriculum_id=curriculum_id,
            exam_season_id=exam_season_id,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ScheduledExamPageOut](
        success=True,
        message="Scheduled exams retrieved.",
        data=dtos.ScheduledExamPageOut(
            items=tuple(
                dtos.ScheduledExamSummaryOut.model_validate(item, from_attributes=True)
                for item in page.items
            ),
            next_cursor=page.next_cursor,
        ),
    )


@router.put(
    "/admin/scheduled-exams/{scheduled_exam_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ScheduledExamDetailOut],
    response_description="Scheduled exam updated.",
    summary="Update future scheduled exam (admin)",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "Scheduled exam fields, subjects, or sections are invalid.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage scheduled exams.",
            status.HTTP_404_NOT_FOUND: "Scheduled exam or referenced catalog items were not found.",
            status.HTTP_409_CONFLICT: (
                "Scheduled exam date has already arrived/passed, student analyses "
                "exist for it, or another exam exists for the same provider, curriculum, and date."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The path or request body is invalid.",
        }
    ),
)
async def update_scheduled_exam(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    scheduled_exam_id: domain.ScheduledExamId,
    payload: dtos.UpdateScheduledExamIn,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.ScheduledExamDetailOut]:
    actor = _actor(identity)
    try:
        result = await service.update_scheduled_exam(
            actor,
            application.UpdateScheduledExamCommand(
                scheduled_exam_id=scheduled_exam_id,
                provider=payload.provider,
                curriculum_id=payload.curriculum_id,
                exam_season_id=payload.exam_season_id,
                exam_date=payload.exam_date,
                subjects=_to_subject_inputs(payload.subjects),
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ScheduledExamDetailOut](
        success=True,
        message="Scheduled exam updated.",
        data=dtos.ScheduledExamDetailOut.model_validate(result, from_attributes=True),
    )


@router.delete(
    "/admin/scheduled-exams/{scheduled_exam_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Scheduled exam deleted.",
    summary="Delete future scheduled exam (admin)",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage scheduled exams.",
            status.HTTP_404_NOT_FOUND: "Scheduled exam not found.",
            status.HTTP_409_CONFLICT: (
                "Scheduled exam date has already arrived/passed or student analyses exist for it."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The path parameter is invalid.",
        }
    ),
)
async def delete_scheduled_exam(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    scheduled_exam_id: domain.ScheduledExamId,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[None]:
    actor = _actor(identity)
    try:
        await service.delete_scheduled_exam(
            actor,
            application.DeleteScheduledExamCommand(
                scheduled_exam_id=scheduled_exam_id,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[None](
        success=True,
        message="Scheduled exam deleted.",
        data=None,
    )


# ============================== Scheduled Exam Discovery Endpoints ==============================


@router.get(
    "/scheduled-exams",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.AvailableScheduledExamListOut],
    response_description="Available scheduled exam dates retrieved.",
    summary="List available scheduled exam dates for student dropdown",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "A student account is required.",
            status.HTTP_404_NOT_FOUND: "Student has no active curriculum.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The query parameters are invalid.",
        }
    ),
)
async def list_available_scheduled_exams(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    provider: Annotated[
        domain.ExamProvider,
        Query(
            description="Exam provider selected in the first dropdown (maze or ghalamchi)."
        ),
    ],
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.AvailableScheduledExamListOut]:
    actor = _actor(identity)
    try:
        items = await query_service.list_available_scheduled_exams(
            actor,
            provider=provider,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.AvailableScheduledExamListOut](
        success=True,
        message="Available scheduled exams retrieved.",
        data=dtos.AvailableScheduledExamListOut(
            items=tuple(
                dtos.AvailableScheduledExamOut.model_validate(
                    item, from_attributes=True
                )
                for item in items
            )
        ),
    )


@router.get(
    "/scheduled-exams/{scheduled_exam_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ScheduledExamDetailOut],
    response_description="Scheduled exam detail retrieved.",
    summary="Get scheduled exam subjects, question totals, and allowed sections",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to scheduled exam.",
            status.HTTP_404_NOT_FOUND: "Scheduled exam not found.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The path parameter is invalid.",
        }
    ),
)
async def get_scheduled_exam(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    scheduled_exam_id: domain.ScheduledExamId,
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.ScheduledExamDetailOut]:
    actor = _actor(identity)
    try:
        result = await query_service.get_scheduled_exam(actor, scheduled_exam_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ScheduledExamDetailOut](
        success=True,
        message="Scheduled exam retrieved.",
        data=dtos.ScheduledExamDetailOut.model_validate(result, from_attributes=True),
    )


# ============================== Exam Analysis Endpoints ==============================


@router.get(
    "",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamAnalysisSummaryPageOut],
    response_description="The student's exam analyses were retrieved.",
    summary="List own exam analyses",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: (
                "The pagination cursor or exam date range is invalid."
            ),
            status.HTTP_401_UNAUTHORIZED: (
                "Authentication credentials were not provided."
            ),
            status.HTTP_403_FORBIDDEN: "A student account is required.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: (
                "The query parameters are invalid."
            ),
        }
    ),
)
async def list_own_exam_analyses(
    request: Request,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
    exam_status: Annotated[
        application.StudentExamAnalysisStatus | None,
        Query(
            alias="status",
            description="Optional student-visible lifecycle status to include.",
        ),
    ] = None,
    period: Annotated[
        list[str] | None,
        Query(
            min_length=1,
            max_length=12,
            description=(
                "Inclusive exam-date range formatted as YYYY-MM-DD,YYYY-MM-DD. "
                "Repeat this parameter to select up to 12 disjoint ranges."
            ),
        ),
    ] = None,
    cursor: Annotated[
        str | None,
        Query(description="Opaque cursor returned by the previous page."),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=100, description="Maximum number of exams to return."),
    ] = 20,
) -> HTTPResponse[dtos.ExamAnalysisSummaryPageOut]:
    _reject_legacy_date_bounds(request)
    try:
        page = await query_service.list_own_exam_analyses(
            _actor(identity),
            status=exam_status,
            periods=_parse_periods(period),
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamAnalysisSummaryPageOut](
        success=True,
        message="Exam analyses retrieved.",
        data=dtos.ExamAnalysisSummaryPageOut(
            items=tuple(
                dtos.ExamAnalysisSummaryOut.model_validate(item) for item in page.items
            ),
            next_cursor=page.next_cursor,
        ),
    )


@router.get(
    "/students/{student_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.CounselorExamAnalysisSummaryPageOut],
    response_description="The assigned student's completed exam analyses were retrieved.",
    summary="List an assigned student's completed exam analyses",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: (
                "The pagination cursor or exam date range is invalid."
            ),
            status.HTTP_401_UNAUTHORIZED: (
                "Authentication credentials were not provided."
            ),
            status.HTTP_403_FORBIDDEN: (
                "A counselor or administrator currently assigned to the student "
                "is required."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: (
                "The path or query parameters are invalid."
            ),
        }
    ),
)
async def list_student_exam_analyses(
    request: Request,
    student_id: domain.UserId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
    read_filter: Annotated[
        application.ExamAnalysisReadFilter | None,
        Query(
            description=(
                "Optional filter by counselor read status. Accepts 'all', "
                "'read', 'unread', or 'unassigned'. Defaults to 'all'."
            ),
        ),
    ] = application.ExamAnalysisReadFilter.ALL,
    period: Annotated[
        list[str] | None,
        Query(
            min_length=1,
            max_length=12,
            description=(
                "Inclusive exam-date range formatted as YYYY-MM-DD,YYYY-MM-DD. "
                "Repeat this parameter to select up to 12 disjoint ranges."
            ),
        ),
    ] = None,
    cursor: Annotated[
        str | None,
        Query(description="Opaque cursor returned by the previous page."),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=100, description="Maximum number of exams to return."),
    ] = 20,
) -> HTTPResponse[dtos.CounselorExamAnalysisSummaryPageOut]:
    _reject_legacy_date_bounds(request)
    try:
        page = await query_service.list_student_exam_analyses(
            _actor(identity),
            student_id,
            read_filter=read_filter,
            periods=_parse_periods(period),
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.CounselorExamAnalysisSummaryPageOut](
        success=True,
        message="Completed exam analyses retrieved.",
        data=dtos.CounselorExamAnalysisSummaryPageOut(
            items=tuple(
                dtos.CounselorExamAnalysisSummaryOut.model_validate(item)
                for item in page.items
            ),
            next_cursor=page.next_cursor,
        ),
    )


@router.post(
    "/students/unread-status/query",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.StudentUnreadExamAnalysisStatusQueryOut],
    response_description="Assigned students' unread exam-analysis statuses retrieved.",
    summary="Query assigned-student unread exam-analysis statuses",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: (
                "Authentication credentials were not provided."
            ),
            status.HTTP_403_FORBIDDEN: (
                "A counselor or administrator assigned to every requested student "
                "is required."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The request body is invalid.",
        }
    ),
)
async def query_student_unread_exam_analysis_statuses(
    payload: dtos.StudentUnreadExamAnalysisStatusQueryIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.StudentUnreadExamAnalysisStatusQueryOut]:
    try:
        views = await query_service.query_unread_statuses(
            _actor(identity), tuple(payload.student_ids)
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.StudentUnreadExamAnalysisStatusQueryOut](
        success=True,
        message="Unread exam-analysis statuses retrieved.",
        data=dtos.StudentUnreadExamAnalysisStatusQueryOut(
            items=tuple(
                dtos.StudentUnreadExamAnalysisStatusOut.model_validate(
                    view, from_attributes=True
                )
                for view in views
            )
        ),
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
    response_description="Exam analysis draft created.",
    summary="Create draft exam analysis for a scheduled exam",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: (
                "The scheduled exam belongs to an inactive season or its date has not arrived yet."
            ),
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: (
                "Access denied. Only students can create exam analyses, and the "
                "scheduled exam must belong to the student's active curriculum."
            ),
            status.HTTP_404_NOT_FOUND: "Scheduled exam or active student curriculum was not found.",
            status.HTTP_409_CONFLICT: (
                "A draft exam already exists or the student already has an analysis "
                "for this scheduled exam."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The request body is invalid.",
        }
    ),
)
async def create_exam_analysis(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    payload: dtos.CreateExamAnalysisIn,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.ExamAnalysisDetailOut]:
    actor = _actor(identity)
    try:
        result = await service.create_draft(
            actor,
            application.CreateExamAnalysisCommand(
                scheduled_exam_id=payload.scheduled_exam_id,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamAnalysisDetailOut](
        success=True,
        message="Exam analysis draft created.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
    )


@router.post(
    "/comparison",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamComparisonOut],
    response_description="Exam analysis comparison retrieved.",
    summary="Compare completed exam analyses",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: (
                "The exams do not belong to one student or a selected subject "
                "is not common to every exam."
            ),
            status.HTTP_401_UNAUTHORIZED: (
                "Authentication credentials were not provided."
            ),
            status.HTTP_403_FORBIDDEN: (
                "The student does not own the exams, the counselor or "
                "administrator is not assigned to the student, or the role is "
                "unsupported."
            ),
            status.HTTP_404_NOT_FOUND: (
                "A selected exam analysis or its completed report was not found."
            ),
            status.HTTP_409_CONFLICT: (
                "One or more selected exam analyses are not completed."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: (
                "The request identifiers, selection counts, or uniqueness "
                "constraints are invalid."
            ),
        }
    ),
)
async def compare_exam_analyses(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    payload: dtos.CompareExamAnalysesIn,
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.ExamComparisonOut]:
    try:
        comparison = await query_service.compare_exam_analyses(
            _actor(identity),
            exam_analysis_ids=tuple(payload.exam_analysis_ids),
            subject_ids=tuple(payload.subject_ids),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamComparisonOut](
        success=True,
        message="Exam analyses compared.",
        data=dtos.ExamComparisonOut.model_validate(comparison, from_attributes=True),
    )


@router.get(
    "/{exam_analysis_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
    response_description="Exam analysis detail retrieved.",
    summary="Get/resume exam analysis detail",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
            status.HTTP_404_NOT_FOUND: "Exam analysis not found.",
        }
    ),
)
async def get_exam_analysis(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.ExamAnalysisDetailOut]:
    actor = _actor(identity)
    try:
        detail_result = await query_service.get_exam_analysis(actor, exam_analysis_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamAnalysisDetailOut](
        success=True,
        message="Exam analysis retrieved.",
        data=dtos.ExamAnalysisDetailOut.model_validate(
            detail_result, from_attributes=True
        ),
    )


@router.delete(
    "/{exam_analysis_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Exam analysis draft deleted.",
    summary="Delete draft exam analysis",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
            status.HTTP_404_NOT_FOUND: "Exam analysis not found.",
            status.HTTP_409_CONFLICT: "Only draft exam analyses can be deleted.",
        }
    ),
)
async def delete_exam_analysis_draft(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[None]:
    actor = _actor(identity)
    try:
        await service.delete_draft(
            actor,
            application.DeleteExamAnalysisDraftCommand(
                exam_analysis_id=exam_analysis_id,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[None](
        success=True,
        message="Exam analysis draft deleted.",
        data=None,
    )


@router.get(
    "/{exam_analysis_id}/report",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamAnalysisReportOut],
    response_description=(
        "Exam analysis report retrieved. Assigned counselor or administrator "
        "access marks the exam as read."
    ),
    summary="Get completed exam analysis report projection",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis report.",
            status.HTTP_404_NOT_FOUND: "Exam analysis or report not found.",
        }
    ),
)
async def get_exam_report(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.ExamAnalysisReportOut]:
    actor = _actor(identity)
    try:
        report_result = await query_service.get_completed_exam_report(
            actor, exam_analysis_id
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamAnalysisReportOut](
        success=True,
        message="Exam analysis report retrieved.",
        data=dtos.ExamAnalysisReportOut.model_validate(
            report_result, from_attributes=True
        ),
    )


@router.get(
    "/{exam_analysis_id}/subjects/{subject_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.SubjectQuestionDetailOut],
    response_description="Subject question details retrieved.",
    summary="Get subject question details",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam subject detail.",
            status.HTTP_404_NOT_FOUND: "Exam analysis or subject result not found.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The path parameters are invalid.",
        }
    ),
)
async def get_subject_question_detail(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    subject_id: domain.SubjectId,
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.SubjectQuestionDetailOut]:
    try:
        result = await query_service.get_subject_question_detail(
            _actor(identity),
            exam_analysis_id,
            subject_id,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.SubjectQuestionDetailOut](
        success=True,
        message="Subject question details retrieved.",
        data=dtos.SubjectQuestionDetailOut.model_validate(
            result,
            from_attributes=True,
        ),
    )


@router.put(
    "/{exam_analysis_id}/subjects/{subject_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
    response_description="Subject result saved.",
    summary="Upsert subject result",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: (
                "Subject result counts are invalid or the subject is not part of "
                "this scheduled exam."
            ),
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
            status.HTTP_404_NOT_FOUND: "Exam analysis not found.",
            status.HTTP_409_CONFLICT: "Only draft exam analyses can be updated, or the version conflicts.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The request body or path parameters are invalid.",
        }
    ),
)
async def upsert_subject_result(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    subject_id: domain.SubjectId,
    payload: dtos.UpsertSubjectResultIn,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.ExamAnalysisDetailOut]:
    actor = _actor(identity)
    try:
        result = await service.upsert_subject_result(
            actor,
            application.UpsertSubjectResultCommand(
                exam_analysis_id=exam_analysis_id,
                subject_id=subject_id,
                correct=payload.correct,
                wrong=payload.wrong,
                unanswered=payload.unanswered,
                uncertain_correct=payload.uncertain_correct,
                version=payload.version,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamAnalysisDetailOut](
        success=True,
        message="Subject result saved.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
    )


@router.delete(
    "/{exam_analysis_id}/subjects/{subject_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Subject result deleted.",
    summary="Delete subject result from draft exam analysis",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Only the student creator may delete the subject result.",
            status.HTTP_404_NOT_FOUND: "Exam analysis or subject result not found.",
            status.HTTP_409_CONFLICT: "Only draft exam analysis subjects can be deleted, or the version conflicts.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The path parameters or version are invalid.",
        }
    ),
)
async def delete_subject_result(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    subject_id: domain.SubjectId,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
    version: Annotated[
        int,
        Query(gt=0, description="Last-seen exam analysis aggregate version."),
    ],
) -> HTTPResponse[None]:
    try:
        await service.delete_subject_result(
            _actor(identity),
            application.DeleteSubjectResultCommand(
                exam_analysis_id=exam_analysis_id,
                subject_id=subject_id,
                version=version,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[None](
        success=True,
        message="Subject result deleted.",
        data=None,
    )


@router.put(
    "/{exam_analysis_id}/subjects/{subject_id}/questions",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
    response_description="Question analyses saved.",
    summary="Batch upsert question analyses",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: (
                "Question analyses exceed allowed limits, have invalid question "
                "numbers, or reference sections outside this scheduled exam subject."
            ),
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
            status.HTTP_404_NOT_FOUND: "Exam analysis or subject result not found.",
            status.HTTP_409_CONFLICT: "Only draft exam analyses can be updated, or the version conflicts.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The request body or path parameters are invalid.",
        }
    ),
)
async def batch_upsert_questions(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    subject_id: domain.SubjectId,
    payload: dtos.UpsertQuestionAnalysesIn,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.ExamAnalysisDetailOut]:
    actor = _actor(identity)
    try:
        questions_input = [
            application.QuestionAnalysisInput(
                question_number=q.question_number,
                section_id=q.section_id,
                response_status=q.response_status,
                reason=q.reason,
                solution_understanding=q.solution_understanding,
            )
            for q in payload.questions
        ]
        result = await service.batch_upsert_question_analyses(
            actor,
            application.UpsertQuestionAnalysesCommand(
                exam_analysis_id=exam_analysis_id,
                subject_id=subject_id,
                version=payload.version,
                questions=questions_input,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamAnalysisDetailOut](
        success=True,
        message="Question analyses saved.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
    )


@router.post(
    "/{exam_analysis_id}/complete",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
    response_description="Exam analysis completed.",
    summary="Complete exam analysis",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "Exam analysis is incomplete.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
            status.HTTP_404_NOT_FOUND: "Exam analysis not found.",
            status.HTTP_409_CONFLICT: "Only draft exam analyses can be completed, the analysis is already completed, or the version conflicts.",
        }
    ),
)
async def complete_exam_analysis(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
    payload: dtos.CompleteExamAnalysisIn | None = None,
) -> HTTPResponse[dtos.ExamAnalysisDetailOut]:
    actor = _actor(identity)
    try:
        result = await service.complete(
            actor,
            application.CompleteExamAnalysisCommand(
                exam_analysis_id=exam_analysis_id,
                version=payload.version if payload is not None else None,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamAnalysisDetailOut](
        success=True,
        message="Exam analysis completed.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
    )
