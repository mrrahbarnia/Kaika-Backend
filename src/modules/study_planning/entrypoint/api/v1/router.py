from datetime import date
from typing import Annotated, NoReturn, assert_never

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
    if isinstance(
        error,
        (
            domain.InvalidStudyPlan,
            domain.InvalidStudyPlanReport,
            application.StudyPlanReportContentInvalid,
            ValueError,
        ),
    ):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.StudyPlanningAccessDenied):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (
            application.StudyPlanNotFound,
            application.StudyPlanCatalogNotFound,
            application.StudyPlanDirectoryReferenceNotFound,
            application.StudyPlanReportTargetNotFound,
            application.FavoriteStudyPlanNotFound,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        error,
        (
            DomainError,
            application.StudyPlanAlreadyExists,
            application.FavoriteStudyPlanLimitReached,
            application.StudyPlanReportConflict,
        ),
    ):
        code = status.HTTP_409_CONFLICT
    else:
        raise error

    raise AppBaseException(
        message=str(error), success=False, status_code=code
    ) from error


def _actor(
    identity: TokenIdentity, *, allow_admin_as_counselor: bool = False
) -> application.ActorContext:
    is_counselor = identity.role is identity_domain.PlatformRole.COUNSELOR
    if allow_admin_as_counselor:
        is_counselor = is_counselor or (
            identity.role is identity_domain.PlatformRole.ADMIN
        )
    return application.ActorContext(
        user_id=domain.CreatorId(identity.user_id),
        is_student=identity.role is identity_domain.PlatformRole.USER,
        is_counselor=is_counselor,
        is_admin=identity.role is identity_domain.PlatformRole.ADMIN,
    )


def _blocks(payload: list[dtos.PlanBlockIn]) -> tuple[application.BlockInput, ...]:
    blocks: list[application.BlockInput] = []
    for item in payload:
        match item:
            case dtos.ActivityBlockIn() as activity:
                blocks.append(
                    application.ActivityBlockInput(
                        start_time=activity.start_time,
                        end_time=activity.end_time,
                        activity_type=activity.activity_type,
                        note=activity.note,
                    )
                )
            case dtos.StudyBlockIn() as study:
                blocks.append(
                    application.StudyBlockInput(
                        start_time=study.start_time,
                        end_time=study.end_time,
                        catalog_id=study.catalog_id,
                        material=study.material,
                        resource_ids=tuple(study.resource_ids),
                        note=study.note,
                    )
                )
            case dtos.ReviewBlockIn() as review:
                blocks.append(
                    application.ReviewBlockInput(
                        start_time=review.start_time,
                        end_time=review.end_time,
                        catalog_id=review.catalog_id,
                        material=review.material,
                        resource_ids=tuple(review.resource_ids),
                        note=review.note,
                    )
                )
            case dtos.VideoBlockIn() as video:
                blocks.append(
                    application.VideoBlockInput(
                        start_time=video.start_time,
                        end_time=video.end_time,
                        catalog_id=video.catalog_id,
                        instructor_ids=tuple(video.instructor_ids),
                        note=video.note,
                    )
                )
            case dtos.QuestionsBlockIn() as questions:
                blocks.append(
                    application.QuestionsBlockInput(
                        start_time=questions.start_time,
                        end_time=questions.end_time,
                        catalog_id=questions.catalog_id,
                        question_type=questions.question_type,
                        question_mode=questions.question_mode,
                        question_origin=questions.question_origin,
                        suggested_question_count=questions.suggested_question_count,
                        resource_ids=tuple(questions.resource_ids),
                        note=questions.note,
                    )
                )
            case _:
                assert_never(item)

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


def _favorite_out(view: application.FavoritePlanView) -> dtos.FavoritePlanOut:
    return dtos.FavoritePlanOut.model_validate(view, from_attributes=True)


def _favorite_summary_out(
    view: application.FavoritePlanSummaryView,
) -> dtos.FavoritePlanSummaryOut:
    return dtos.FavoritePlanSummaryOut.model_validate(view, from_attributes=True)


def _detail_out(view: application.PlanDetailView) -> dtos.PlanDetailOut:
    plan = view.plan
    todos: list[dtos.PlanTodoDetailOut] = []
    for todo_item in plan.todos:
        todo_report = view.reports.todo_reports.get(todo_item.todo_id)
        values: dict[str, object] = {
            **todo_item.__dict__,
            "report": (
                dtos.CompletionReportOut.model_validate(
                    todo_report, from_attributes=True
                )
                if todo_report is not None
                else None
            ),
        }
        if isinstance(todo_item, application.WakeUpTodoView):
            todos.append(dtos.WakeUpTodoDetailOut.model_validate(values))
        elif isinstance(todo_item, application.SleepTodoView):
            todos.append(dtos.SleepTodoDetailOut.model_validate(values))
        else:
            todos.append(dtos.OtherTodoDetailOut.model_validate(values))

    blocks: list[dtos.PlanBlockDetailOut] = []
    for block_item in plan.blocks:
        block_values: dict[str, object] = {**block_item.__dict__}
        match block_item:
            case application.ActivityBlockView() as activity:
                activity_report = view.reports.activity_reports.get(activity.block_id)
                block_values["report"] = (
                    dtos.CompletionReportOut.model_validate(
                        activity_report, from_attributes=True
                    )
                    if activity_report is not None
                    else None
                )
                blocks.append(dtos.ActivityBlockDetailOut.model_validate(block_values))
            case application.StudyBlockView() as study:
                learning_report = view.reports.learning_reports.get(study.block_id)
                block_values["report"] = (
                    dtos.LearningReportOut.model_validate(
                        learning_report, from_attributes=True
                    )
                    if learning_report is not None
                    else None
                )
                blocks.append(dtos.StudyBlockDetailOut.model_validate(block_values))
            case application.ReviewBlockView() as review:
                learning_report = view.reports.learning_reports.get(review.block_id)
                block_values["report"] = (
                    dtos.LearningReportOut.model_validate(
                        learning_report, from_attributes=True
                    )
                    if learning_report is not None
                    else None
                )
                blocks.append(dtos.ReviewBlockDetailOut.model_validate(block_values))
            case application.VideoBlockView() as video:
                learning_report = view.reports.learning_reports.get(video.block_id)
                block_values["report"] = (
                    dtos.LearningReportOut.model_validate(
                        learning_report, from_attributes=True
                    )
                    if learning_report is not None
                    else None
                )
                blocks.append(dtos.VideoBlockDetailOut.model_validate(block_values))
            case application.QuestionsBlockView() as questions:
                learning_report = view.reports.learning_reports.get(questions.block_id)
                result = view.reports.question_results.get(questions.block_id)
                learning_out = (
                    dtos.LearningReportOut.model_validate(
                        learning_report, from_attributes=True
                    )
                    if learning_report is not None
                    else None
                )
                result_out = (
                    dtos.QuestionResultOut.model_validate(result, from_attributes=True)
                    if result is not None
                    else None
                )
                block_values["report"] = (
                    dtos.QuestionsReportOut(
                        learning=learning_out,
                        question_result=result_out,
                    )
                    if learning_out is not None or result_out is not None
                    else None
                )
                blocks.append(dtos.QuestionsBlockDetailOut.model_validate(block_values))
            case _:
                assert_never(block_item)

    return dtos.PlanDetailOut(
        plan_id=plan.plan_id,
        student_id=plan.student_id,
        source=plan.source,
        creator_id=plan.creator_id,
        plan_date=plan.plan_date,
        revision=plan.revision,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
        todos=tuple(todos),
        blocks=tuple(blocks),
    )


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

SELF_CREATE_ERRORS = documented_errors(
    {
        status.HTTP_400_BAD_REQUEST: "The complete plan content is invalid.",
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_403_FORBIDDEN: "Only students may create self study plans.",
        status.HTTP_404_NOT_FOUND: (
            "The catalog item, resource, or instructor was not found."
        ),
        status.HTTP_409_CONFLICT: "A self-authored plan already exists or is invalid.",
    }
)

FAVORITE_ERRORS = documented_errors(
    {
        status.HTTP_400_BAD_REQUEST: "The favorite plan content or name is invalid.",
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_403_FORBIDDEN: "Only the favorite plan owner may access it.",
        status.HTTP_404_NOT_FOUND: "The favorite plan was not found.",
        status.HTTP_409_CONFLICT: "The favorite limit was reached or the revision is stale.",
        status.HTTP_422_UNPROCESSABLE_CONTENT: "The favorite plan payload is invalid.",
    }
)


@router.post(
    "/favorite-plans",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.FavoritePlanOut],
    response_description="Favorite study plan created.",
    responses=FAVORITE_ERRORS,
)
async def create_favorite_plan(
    payload: dtos.CreateFavoritePlanIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.FavoriteStudyPlanService, Depends(dependencies.get_favorite_service)
    ],
) -> HTTPResponse[dtos.FavoritePlanOut]:
    try:
        view = await service.create(
            _actor(identity),
            application.FavoriteScheduleInput(
                name=payload.name,
                todos=_todos(payload.todos),
                blocks=_blocks(payload.blocks),
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True, message="Favorite study plan created.", data=_favorite_out(view)
    )


@router.get(
    "/favorite-plans",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.FavoritePlanSummaryListOut],
    response_description="Favorite study plan summaries retrieved.",
    responses=FAVORITE_ERRORS,
)
async def list_favorite_plans(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.FavoriteStudyPlanService, Depends(dependencies.get_favorite_service)
    ],
) -> HTTPResponse[dtos.FavoritePlanSummaryListOut]:
    try:
        views = await service.list(_actor(identity))
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Favorite study plans retrieved.",
        data=dtos.FavoritePlanSummaryListOut(
            items=tuple(_favorite_summary_out(view) for view in views)
        ),
    )


@router.get(
    "/favorite-plans/{favorite_plan_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.FavoritePlanOut],
    response_description="Favorite study plan retrieved.",
    responses=FAVORITE_ERRORS,
)
async def get_favorite_plan(
    favorite_plan_id: domain.FavoritePlanId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.FavoriteStudyPlanService, Depends(dependencies.get_favorite_service)
    ],
) -> HTTPResponse[dtos.FavoritePlanOut]:
    try:
        view = await service.get(_actor(identity), favorite_plan_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True, message="Favorite study plan retrieved.", data=_favorite_out(view)
    )


@router.put(
    "/favorite-plans/{favorite_plan_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.FavoritePlanOut],
    response_description="Favorite study plan replaced.",
    responses=FAVORITE_ERRORS,
)
async def replace_favorite_plan(
    favorite_plan_id: domain.FavoritePlanId,
    payload: dtos.ReplaceFavoritePlanIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.FavoriteStudyPlanService, Depends(dependencies.get_favorite_service)
    ],
) -> HTTPResponse[dtos.FavoritePlanOut]:
    try:
        view = await service.replace(
            _actor(identity),
            favorite_plan_id,
            application.ReplaceFavoriteCommand(
                expected_revision=payload.expected_revision,
                name=payload.name,
                todos=_todos(payload.todos),
                blocks=_blocks(payload.blocks),
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True, message="Favorite study plan replaced.", data=_favorite_out(view)
    )


@router.delete(
    "/favorite-plans/{favorite_plan_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Favorite study plan deleted.",
    responses=FAVORITE_ERRORS,
)
async def delete_favorite_plan(
    favorite_plan_id: domain.FavoritePlanId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.FavoriteStudyPlanService, Depends(dependencies.get_favorite_service)
    ],
) -> HTTPResponse[None]:
    try:
        await service.delete(_actor(identity), favorite_plan_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(success=True, message="Favorite study plan deleted.", data=None)


@router.post(
    "/plans/self",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.PlanOut],
    response_description="Self-authored daily plan created.",
    responses=SELF_CREATE_ERRORS,
)
async def create_self_plan(
    payload: dtos.CreatePlanIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.StudyPlanService, Depends(dependencies.get_service)],
) -> HTTPResponse[dtos.PlanOut]:
    try:
        view = await service.create_self(
            _actor(identity),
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
    response_description="Assigned-student plan created.",
    responses=COMMON_WRITE_ERRORS,
)
async def create_student_plan(
    student_id: domain.StudentId,
    payload: dtos.CreatePlanIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.StudyPlanService, Depends(dependencies.get_service)],
) -> HTTPResponse[dtos.PlanOut]:
    try:
        view = await service.create_for_student(
            _actor(identity, allow_admin_as_counselor=True),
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
    response_description=(
        "The caller's plan summaries for the requested dates and source retrieved."
    ),
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Only students may retrieve their study plans.",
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
    source: Annotated[
        domain.PlanSource,
        Query(
            description=(
                "The source of the study plans: 'self' for self-authored plans, "
                "or 'counselor' for plans created by an assigned counselor. "
                "Defaults to 'self'."
            ),
        ),
    ] = domain.PlanSource.SELF,
) -> HTTPResponse[dtos.PlanSummaryListOut]:
    try:
        views = await query.list_own(_actor(identity), tuple(dates), source=source)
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
            status.HTTP_403_FORBIDDEN: (
                "A counselor or administrator assigned to this student is required."
            ),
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
        views = await query.list_for_student(
            _actor(identity, allow_admin_as_counselor=True),
            student_id,
            tuple(dates),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study plans retrieved.",
        data=dtos.PlanSummaryListOut(items=tuple(_summary_out(view) for view in views)),
    )


@router.post(
    "/students/future-plan-status/query",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.StudentFuturePlanStatusQueryOut],
    response_description="Assigned students' future plan statuses retrieved.",
    summary="Query assigned-student future plan statuses",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: (
                "A counselor or administrator assigned to every requested student "
                "is required."
            ),
        }
    ),
)
async def query_student_future_plan_statuses(
    payload: dtos.StudentFuturePlanStatusQueryIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyPlanQueryService, Depends(dependencies.get_query_service)
    ],
) -> HTTPResponse[dtos.StudentFuturePlanStatusQueryOut]:
    try:
        result = await query.query_future_plan_statuses(
            _actor(identity, allow_admin_as_counselor=True),
            tuple(payload.student_ids),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.StudentFuturePlanStatusQueryOut](
        success=True,
        message="Future plan statuses retrieved.",
        data=dtos.StudentFuturePlanStatusQueryOut(
            future_days=result.future_days,
            items=tuple(
                dtos.StudentFuturePlanStatusOut.model_validate(
                    view, from_attributes=True
                )
                for view in result.items
            ),
        ),
    )


@router.get(
    "/plans/{plan_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.PlanDetailOut],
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
) -> HTTPResponse[dtos.PlanDetailOut]:
    try:
        view = await query.get(_actor(identity, allow_admin_as_counselor=True), plan_id)

    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True, message="Study plan retrieved.", data=_detail_out(view)
    )


REPORT_WRITE_ERRORS = documented_errors(
    {
        status.HTTP_400_BAD_REQUEST: "The report content is invalid.",
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_403_FORBIDDEN: "Only the student owning the plan may report.",
        status.HTTP_404_NOT_FOUND: "The report target was not found.",
        status.HTTP_409_CONFLICT: "The report window or current block state is invalid.",
    }
)


@router.put(
    "/todos/{todo_id}/report",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.CompletionReportOut],
    response_description="Todo report created or replaced.",
    responses=REPORT_WRITE_ERRORS,
)
async def report_todo(
    todo_id: domain.PlanTodoId,
    payload: dtos.CompletionReportIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.StudyPlanReportService,
        Depends(dependencies.get_report_service),
    ],
) -> HTTPResponse[dtos.CompletionReportOut]:
    try:
        view = await service.report_todo(
            _actor(identity),
            todo_id,
            application.CompletionReportCommand(
                completed=payload.completed, note=payload.note
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Todo report saved.",
        data=dtos.CompletionReportOut.model_validate(view, from_attributes=True),
    )


@router.put(
    "/activity-blocks/{block_id}/report",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.CompletionReportOut],
    response_description="Activity report created or replaced.",
    responses=REPORT_WRITE_ERRORS,
)
async def report_activity(
    block_id: domain.PlanBlockId,
    payload: dtos.CompletionReportIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.StudyPlanReportService,
        Depends(dependencies.get_report_service),
    ],
) -> HTTPResponse[dtos.CompletionReportOut]:
    try:
        view = await service.report_activity(
            _actor(identity),
            block_id,
            application.CompletionReportCommand(
                completed=payload.completed, note=payload.note
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Activity report saved.",
        data=dtos.CompletionReportOut.model_validate(view, from_attributes=True),
    )


@router.put(
    "/question-blocks/{block_id}/report",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.QuestionResultOut],
    response_description="Question result created or replaced.",
    responses=REPORT_WRITE_ERRORS,
)
async def report_question_result(
    block_id: domain.PlanBlockId,
    payload: dtos.QuestionResultIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.StudyPlanReportService,
        Depends(dependencies.get_report_service),
    ],
) -> HTTPResponse[dtos.QuestionResultOut]:
    try:
        view = await service.report_question_result(
            _actor(identity),
            block_id,
            application.QuestionResultCommand(
                actual_question_count=payload.actual_question_count,
                wrong_question_count=payload.wrong_question_count,
                unanswered_question_count=payload.unanswered_question_count,
                wrong_reason=payload.wrong_reason,
                unanswered_reason=payload.unanswered_reason,
                wrong_reason_other_note=payload.wrong_reason_other_note,
                unanswered_reason_other_note=payload.unanswered_reason_other_note,
                note=payload.note,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Question result saved.",
        data=dtos.QuestionResultOut.model_validate(view, from_attributes=True),
    )


@router.put(
    "/learning-blocks/{block_id}/report",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.LearningReportOut],
    response_description="Learning report created or replaced.",
    responses=REPORT_WRITE_ERRORS,
)
async def report_learning(
    block_id: domain.PlanBlockId,
    payload: dtos.LearningReportIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.StudyPlanReportService,
        Depends(dependencies.get_report_service),
    ],
) -> HTTPResponse[dtos.LearningReportOut]:
    try:
        view = await service.report_learning(
            _actor(identity),
            block_id,
            application.LearningReportCommand(
                note=payload.note,
                incomplete_reason=payload.incomplete_reason,
                incomplete_reason_other_note=payload.incomplete_reason_other_note,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Learning report saved.",
        data=dtos.LearningReportOut.model_validate(view, from_attributes=True),
    )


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
    try:
        view = await service.replace(
            _actor(identity, allow_admin_as_counselor=True),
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
        await service.delete(_actor(identity, allow_admin_as_counselor=True), plan_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(success=True, message="Study plan deleted.", data=None)
