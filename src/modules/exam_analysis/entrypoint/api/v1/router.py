from typing import Annotated, Literal, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.shared.const import DomainError
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/exam-analyses", tags=["exam-analyses"])
unversioned_router = APIRouter(prefix="/exam-analyses", tags=["exam-analyses"])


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
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        error,
        (
            application.ExamAnalysisVersionConflict,
            domain.CompletedAnalysisWouldBecomeInvalid,
            domain.ExamAnalysisAlreadyCompleted,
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
        is_platform_admin=identity.role.value == "admin",
        is_student=identity.role is identity_domain.PlatformRole.USER,
        is_counselor=identity.role is identity_domain.PlatformRole.COUNSELOR,
    )


# ============================== Route Handlers ==============================


async def create_exam_analysis_endpoint(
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

    return HTTPResponse(
        success=True,
        message="Exam analysis draft created.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
    )


async def get_exam_analysis_endpoint(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: UUID,
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
    view: Annotated[
        Literal["detail", "report"],
        Query(description="View mode: full detail or report projection"),
    ] = "detail",
) -> HTTPResponse[dtos.ExamAnalysisDetailOut | dtos.ExamAnalysisReportOut]:
    actor = _actor(identity)
    domain_id = domain.ExamAnalysisId(exam_analysis_id)
    try:
        if view == "report":
            report_result = await query_service.get_completed_exam_report(
                actor, domain_id
            )
            return HTTPResponse(
                success=True,
                message="Exam analysis report retrieved.",
                data=dtos.ExamAnalysisReportOut.model_validate(
                    report_result, from_attributes=True
                ),
            )
        else:
            detail_result = await query_service.get_exam_analysis(actor, domain_id)
            return HTTPResponse(
                success=True,
                message="Exam analysis retrieved.",
                data=dtos.ExamAnalysisDetailOut.model_validate(
                    detail_result, from_attributes=True
                ),
            )
    except Exception as error:
        _raise_http(error)


async def get_exam_report_endpoint(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: UUID,
    query_service: Annotated[
        application.ExamAnalysisQueryService,
        Depends(dependencies.get_exam_analysis_query_service),
    ],
) -> HTTPResponse[dtos.ExamAnalysisReportOut]:
    actor = _actor(identity)
    domain_id = domain.ExamAnalysisId(exam_analysis_id)
    try:
        report_result = await query_service.get_completed_exam_report(
            actor, domain_id
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Exam analysis report retrieved.",
        data=dtos.ExamAnalysisReportOut.model_validate(
            report_result, from_attributes=True
        ),
    )



async def upsert_subject_result_endpoint(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: UUID,
    subject_id: UUID,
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
                exam_analysis_id=domain.ExamAnalysisId(exam_analysis_id),
                subject_id=domain.SubjectId(subject_id),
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

    return HTTPResponse(
        success=True,
        message="Subject result saved.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
    )


async def batch_upsert_questions_endpoint(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: UUID,
    subject_id: UUID,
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
                topic_id=domain.TopicId(q.topic_id),
                response_status=q.response_status,
                reason=q.reason,
                solution_understanding=q.solution_understanding,
            )
            for q in payload.questions
        ]
        result = await service.batch_upsert_question_analyses(
            actor,
            application.UpsertQuestionAnalysesCommand(
                exam_analysis_id=domain.ExamAnalysisId(exam_analysis_id),
                subject_id=domain.SubjectId(subject_id),
                version=payload.version,
                questions=questions_input,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Question analyses saved.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
    )


async def complete_exam_analysis_endpoint(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    exam_analysis_id: UUID,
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
                exam_analysis_id=domain.ExamAnalysisId(exam_analysis_id),
                version=payload.version if payload is not None else None,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Exam analysis completed.",
        data=dtos.ExamAnalysisDetailOut.model_validate(result, from_attributes=True),
    )


# ============================== Route Bindings ==============================

for r in (router, unversioned_router):
    r.add_api_route(
        "",
        create_exam_analysis_endpoint,
        methods=["POST"],
        status_code=status.HTTP_201_CREATED,
        response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
        responses=documented_errors(
            {
                status.HTTP_400_BAD_REQUEST: "The title or exam date is invalid.",
                status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
            }
        ),
        summary="Create draft exam analysis",
    )
    r.add_api_route(
        "/{exam_analysis_id}",
        get_exam_analysis_endpoint,
        methods=["GET"],
        response_model=HTTPResponse[
            dtos.ExamAnalysisDetailOut | dtos.ExamAnalysisReportOut
        ],
        responses=documented_errors(
            {
                status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
                status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
                status.HTTP_404_NOT_FOUND: "Exam analysis or report not found.",
            }
        ),
        summary="Get/resume exam analysis or report",
    )
    r.add_api_route(
        "/{exam_analysis_id}/report",
        get_exam_report_endpoint,
        methods=["GET"],
        response_model=HTTPResponse[dtos.ExamAnalysisReportOut],
        responses=documented_errors(
            {
                status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
                status.HTTP_403_FORBIDDEN: "Access denied to exam analysis report.",
                status.HTTP_404_NOT_FOUND: "Exam analysis or report not found.",
            }
        ),
        summary="Get completed exam analysis report projection",
    )
    r.add_api_route(
        "/{exam_analysis_id}/subjects/{subject_id}",
        upsert_subject_result_endpoint,
        methods=["PUT"],
        response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
        responses=documented_errors(
            {
                status.HTTP_400_BAD_REQUEST: "Subject result counts are invalid.",
                status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
                status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
                status.HTTP_404_NOT_FOUND: "Exam analysis or catalog subject not found.",
                status.HTTP_409_CONFLICT: "Version conflict or would violate completed invariants.",
            }
        ),
        summary="Upsert subject result",
    )
    r.add_api_route(
        "/{exam_analysis_id}/subjects/{subject_id}/questions",
        batch_upsert_questions_endpoint,
        methods=["PUT"],
        response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
        responses=documented_errors(
            {
                status.HTTP_400_BAD_REQUEST: "Question analyses exceed allowed limits or are invalid.",
                status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
                status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
                status.HTTP_404_NOT_FOUND: "Exam analysis, subject result, or topic not found.",
                status.HTTP_409_CONFLICT: "Version conflict or would violate completed invariants.",
            }
        ),
        summary="Batch upsert question analyses",
    )
    r.add_api_route(
        "/{exam_analysis_id}/complete",
        complete_exam_analysis_endpoint,
        methods=["POST"],
        response_model=HTTPResponse[dtos.ExamAnalysisDetailOut],
        responses=documented_errors(
            {
                status.HTTP_400_BAD_REQUEST: "Exam analysis is incomplete.",
                status.HTTP_401_UNAUTHORIZED: "Authentication credentials were not provided.",
                status.HTTP_403_FORBIDDEN: "Access denied to exam analysis.",
                status.HTTP_404_NOT_FOUND: "Exam analysis not found.",
                status.HTTP_409_CONFLICT: "Exam analysis already completed or version conflict.",
            }
        ),
        summary="Complete exam analysis",
    )
