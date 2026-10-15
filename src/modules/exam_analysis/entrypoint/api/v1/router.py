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
            domain.InvalidExamAnalysisTitle,
            domain.InvalidExamDate,
            domain.InvalidSubjectResult,
            domain.InvalidQuestionAnalysis,
            domain.TooManyQuestionAnalysesForResponseState,
            domain.ExamAnalysisIncomplete,
            domain.InvalidPeriodWindow,
            domain.ExamAnalysisWindowNotFound,
            domain.InvalidExamComparison,
            ValueError,
        ),
    ):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.ExamAnalysisAccessDenied):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (
            application.ExamAnalysisNotFound,
            application.SubjectResultNotFound,
            application.ExamAnalysisReportNotFound,
            application.ExamAnalysisCatalogItemNotFound,
            application.PeriodWindowNotFound,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        error,
        (
            application.ExamAnalysisVersionConflict,
            domain.ExamAnalysisCannotBeModified,
            domain.ExamAnalysisDraftAlreadyExists,
            domain.ExamAnalysisQuotaExceeded,
            domain.PeriodWindowOverlap,
            domain.ExamAnalysisAlreadyCompleted,
            domain.ExamComparisonRequiresCompletedAnalyses,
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


# ============================== Admin Period Window Endpoints ==============================


@router.post(
    "/windows",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.PeriodWindowOut],
    response_description="Exam period window created.",
    summary="Create exam period window (admin)",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The period window dates or quota are invalid.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage period windows.",
            status.HTTP_409_CONFLICT: "The period window overlaps with an existing window.",
        }
    ),
)
async def create_period_window(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    payload: dtos.CreatePeriodWindowIn,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.PeriodWindowOut]:
    actor = _actor(identity)
    try:
        result = await service.create_period_window(
            actor,
            application.CreatePeriodWindowCommand(
                start_date=payload.start_date,
                end_date=payload.end_date,
                max_exams=payload.max_exams,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.PeriodWindowOut](
        success=True,
        message="Exam period window created.",
        data=dtos.PeriodWindowOut.model_validate(result, from_attributes=True),
    )


@router.get(
    "/windows",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.PeriodWindowPageOut],
    response_description="Exam period windows retrieved.",
    summary="List exam period windows (admin)",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage period windows.",
        }
    ),
)
async def list_period_windows(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
    cursor: Annotated[
        str | None,
        Query(description="Opaque cursor for pagination from previous response."),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=100, description="Maximum number of windows to return."),
    ] = 20,
) -> HTTPResponse[dtos.PeriodWindowPageOut]:
    actor = _actor(identity)
    try:
        page = await service.list_period_windows(
            actor,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.PeriodWindowPageOut](
        success=True,
        message="Exam period windows retrieved.",
        data=dtos.PeriodWindowPageOut(
            items=tuple(
                dtos.PeriodWindowOut.model_validate(item, from_attributes=True)
                for item in page.items
            ),
            next_cursor=page.next_cursor,
        ),
    )


@router.delete(
    "/windows/{window_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Exam period window deleted.",
    summary="Delete exam period window (admin)",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only platform administrators can manage period windows.",
            status.HTTP_404_NOT_FOUND: "Period window not found.",
        }
    ),
)
async def delete_period_window(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    window_id: domain.PeriodWindowId,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[None]:
    actor = _actor(identity)
    try:
        await service.delete_period_window(actor, window_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[None](
        success=True,
        message="Exam period window deleted.",
        data=None,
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
    summary="Create draft exam analysis",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The title or exam date is invalid, or no window covers the date.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied. Only students can create exam analyses.",
            status.HTTP_409_CONFLICT: "A draft exam already exists or period quota was reached.",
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
                title=payload.title,
                exam_date=payload.exam_date,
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


@router.patch(
    "/{exam_analysis_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
    response_description="Exam analysis draft updated.",
    summary="Update draft exam analysis header",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The title or exam date is invalid, or no window covers the date.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
            status.HTTP_404_NOT_FOUND: "Exam analysis not found.",
            status.HTTP_409_CONFLICT: "Exam analysis cannot be modified, version conflict, or quota exceeded.",
        }
    ),
)
async def update_exam_analysis_draft(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: domain.ExamAnalysisId,
    payload: dtos.UpdateExamAnalysisDraftIn,
    service: Annotated[
        application.ExamAnalysisService,
        Depends(dependencies.get_exam_analysis_service),
    ],
) -> HTTPResponse[dtos.ExamAnalysisDetailOut]:
    actor = _actor(identity)
    try:
        result = await service.update_draft(
            actor,
            application.UpdateExamAnalysisDraftCommand(
                exam_analysis_id=exam_analysis_id,
                version=payload.version,
                title=payload.title,
                exam_date=payload.exam_date,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ExamAnalysisDetailOut](
        success=True,
        message="Exam analysis draft updated.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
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
            status.HTTP_400_BAD_REQUEST: "Subject result counts are invalid.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
            status.HTTP_404_NOT_FOUND: "Exam analysis or catalog subject not found.",
            status.HTTP_409_CONFLICT: "Only draft exam analyses can be updated, or the version conflicts.",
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
                total_questions=payload.total_questions,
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
            status.HTTP_400_BAD_REQUEST: "Question analyses exceed allowed limits or are invalid.",
            status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
            status.HTTP_404_NOT_FOUND: "Exam analysis, subject result, or topic not found.",
            status.HTTP_409_CONFLICT: "Only draft exam analyses can be updated, or the version conflicts.",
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
                topic_id=q.topic_id,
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
