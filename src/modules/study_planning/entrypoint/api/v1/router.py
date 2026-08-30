from datetime import date
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.shared.const import DomainError
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/study-planning", tags=["study-planning"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, (domain.InvalidStudyPlan, ValueError)):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.StudyPlanningAccessDenied):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (
            application.StudyPlanNotFound,
            application.StudyPlanCatalogNotFound,
            application.StudyPlanDirectoryReferenceNotFound,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(error, (DomainError, application.StudyPlanAlreadyExists)):
        code = status.HTTP_409_CONFLICT
    else:
        raise error

    raise AppBaseException(
        message=str(error), success=False, status_code=code
    ) from error


def _actor(identity: TokenIdentity) -> application.ActorContext:
    return application.ActorContext(
        user_id=domain.CreatorId(identity.user_id),
        is_student=identity.role is identity_domain.PlatformRole.USER,
        is_counselor=identity.role is identity_domain.PlatformRole.COUNSELOR,
    )


def _blocks(payload: list[dtos.PlanBlockIn]) -> tuple[application.BlockInput, ...]:
    blocks: list[application.BlockInput] = []
    for item in payload:
        if isinstance(item, dtos.ActivityBlockIn):
            blocks.append(
                application.ActivityBlockInput(
                    start_time=item.start_time,
                    end_time=item.end_time,
                    activity_type=item.activity_type,
                    note=item.note,
                )
            )
        elif isinstance(item, dtos.StudyBlockIn):
            blocks.append(
                application.StudyBlockInput(
                    start_time=item.start_time,
                    end_time=item.end_time,
                    catalog_id=item.catalog_id,
                    material=item.material,
                    resource_ids=tuple(item.resource_ids),
                    note=item.note,
                )
            )
        elif isinstance(item, dtos.ReviewBlockIn):
            blocks.append(
                application.ReviewBlockInput(
                    start_time=item.start_time,
                    end_time=item.end_time,
                    catalog_id=item.catalog_id,
                    material=item.material,
                    resource_ids=tuple(item.resource_ids),
                    note=item.note,
                )
            )
        elif isinstance(item, dtos.VideoBlockIn):
            blocks.append(
                application.VideoBlockInput(
                    start_time=item.start_time,
                    end_time=item.end_time,
                    catalog_id=item.catalog_id,
                    instructor_ids=tuple(item.instructor_ids),
                    note=item.note,
                )
            )
        elif isinstance(item, dtos.QuestionsBlockIn):
            blocks.append(
                application.QuestionsBlockInput(
                    start_time=item.start_time,
                    end_time=item.end_time,
                    catalog_id=item.catalog_id,
                    question_type=item.question_type,
                    question_mode=item.question_mode,
                    question_origin=item.question_origin,
                    question_count=item.question_count,
                    resource_ids=tuple(item.resource_ids),
                    note=item.note,
                )
            )
        else:
            blocks.append(
                application.QuestionReportBlockInput(
                    start_time=item.start_time,
                    end_time=item.end_time,
                    note=item.note,
                )
            )

    return tuple(blocks)


def _todos(payload: list[dtos.PlanTodoIn]) -> tuple[application.TodoInput, ...]:
    todos: list[application.TodoInput] = []
    for item in payload:
        if isinstance(item, dtos.WakeUpTodoIn):
            todos.append(application.WakeUpTodoInput(time=item.time))
        elif isinstance(item, dtos.SleepTodoIn):
            todos.append(application.SleepTodoInput(time=item.time))
        else:
            todos.append(application.OtherTodoInput(text=item.text, time=item.time))

    return tuple(todos)


def _out(view: application.PlanView) -> dtos.PlanOut:
    return dtos.PlanOut.model_validate(view, from_attributes=True)


def _summary_out(view: application.PlanSummaryView) -> dtos.PlanSummaryOut:
    return dtos.PlanSummaryOut.model_validate(view, from_attributes=True)


COMMON_WRITE_ERRORS = documented_errors(
    {
        status.HTTP_400_BAD_REQUEST: "The complete plan content is invalid.",
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_403_FORBIDDEN: "The caller is not permitted to modify this plan.",
        status.HTTP_404_NOT_FOUND: (
            "The plan, assignment, catalog item, resource, or instructor was not found."
        ),
        status.HTTP_409_CONFLICT: "The plan already exists, is frozen, or has a stale revision.",
    }
)


@router.post(
    "/plans/self",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.PlanOut],
    response_description="Self-authored daily plan created.",
    responses=COMMON_WRITE_ERRORS,
)
async def create_self_plan(
    payload: dtos.CreatePlanIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.StudyPlanService, Depends(dependencies.get_service)],
) -> HTTPResponse[dtos.PlanOut]:
    actor = _actor(identity)
    try:
        view = await service.create_self(
            actor,
            application.PlanScheduleInput(
                plan_date=payload.plan_date,
                todos=_todos(payload.todos),
                blocks=_blocks(payload.blocks),
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(success=True, message="Study plan created.", data=_out(view))


@router.post(
    "/students/{student_id}/plans",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.PlanOut],
    response_description="Counselor-authored daily plan created.",
    responses=COMMON_WRITE_ERRORS,
)
async def create_student_plan(
    student_id: domain.StudentId,
    payload: dtos.CreatePlanIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.StudyPlanService, Depends(dependencies.get_service)],
) -> HTTPResponse[dtos.PlanOut]:
    actor = _actor(identity)
    try:
        view = await service.create_for_student(
            actor,
            student_id,
            application.PlanScheduleInput(
                plan_date=payload.plan_date,
                todos=_todos(payload.todos),
                blocks=_blocks(payload.blocks),
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(success=True, message="Study plan created.", data=_out(view))


@router.get(
    "/plans",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.PlanSummaryListOut],
    response_description="Student's plan summaries for the requested dates retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A student account is required.",
        }
    ),
)
async def list_own_plans(
    dates: Annotated[
        list[date],
        Query(
            alias="date",
            min_length=1,
            description=(
                "One or more repeated Gregorian target dates interpreted in "
                "Asia/Tehran, for example ?date=2026-09-01&date=2026-09-02."
            ),
        ),
    ],
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyPlanQueryService, Depends(dependencies.get_query_service)
    ],
) -> HTTPResponse[dtos.PlanSummaryListOut]:
    try:
        views = await query.list_own(_actor(identity), tuple(dates))
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study plans retrieved.",
        data=dtos.PlanSummaryListOut(items=tuple(_summary_out(view) for view in views)),
    )


@router.get(
    "/students/{student_id}/plans",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.PlanSummaryListOut],
    response_description=(
        "Assigned student's plan summaries for the requested dates retrieved."
    ),
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "An assigned counselor is required.",
        }
    ),
)
async def list_student_plans(
    student_id: domain.StudentId,
    dates: Annotated[
        list[date],
        Query(
            alias="date",
            min_length=1,
            description=(
                "One or more repeated Gregorian target dates interpreted in "
                "Asia/Tehran, for example ?date=2026-09-01&date=2026-09-02."
            ),
        ),
    ],
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyPlanQueryService, Depends(dependencies.get_query_service)
    ],
) -> HTTPResponse[dtos.PlanSummaryListOut]:
    try:
        views = await query.list_for_student(_actor(identity), student_id, tuple(dates))
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study plans retrieved.",
        data=dtos.PlanSummaryListOut(items=tuple(_summary_out(view) for view in views)),
    )


@router.get(
    "/plans/{plan_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.PlanOut],
    response_description="Study plan retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot view this plan.",
            status.HTTP_404_NOT_FOUND: "The study plan was not found.",
        }
    ),
)
async def get_plan(
    plan_id: domain.PlanId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyPlanQueryService, Depends(dependencies.get_query_service)
    ],
) -> HTTPResponse[dtos.PlanOut]:
    try:
        view = await query.get(_actor(identity), plan_id)

    except Exception as error:
        _raise_http(error)
    return HTTPResponse(success=True, message="Study plan retrieved.", data=_out(view))


@router.put(
    "/plans/{plan_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.PlanOut],
    response_description="Complete study plan replaced.",
    responses=COMMON_WRITE_ERRORS,
)
async def replace_plan(
    plan_id: domain.PlanId,
    payload: dtos.ReplacePlanIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.StudyPlanService, Depends(dependencies.get_service)],
) -> HTTPResponse[dtos.PlanOut]:
    actor = _actor(identity)
    try:
        view = await service.replace(
            actor,
            plan_id,
            application.ReplacePlanCommand(
                expected_revision=payload.expected_revision,
                todos=_todos(payload.todos),
                blocks=_blocks(payload.blocks),
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(success=True, message="Study plan replaced.", data=_out(view))


@router.delete(
    "/plans/{plan_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Future study plan permanently deleted.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Only the plan creator may delete it.",
            status.HTTP_404_NOT_FOUND: "The study plan was not found.",
            status.HTTP_409_CONFLICT: "The plan's target day has already begun.",
        }
    ),
)
async def delete_plan(
    plan_id: domain.PlanId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.StudyPlanService, Depends(dependencies.get_service)],
) -> HTTPResponse[None]:
    try:
        await service.delete(_actor(identity), plan_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(success=True, message="Study plan deleted.", data=None)
