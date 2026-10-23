from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.study_planning import application as study_planning_application
from src.shared.const import DomainError
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import (
    get_optional_token_payload,
    get_token_payload,
)

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/study", tags=["study"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(
        error,
        (
            domain.InvalidRoomConfiguration,
            domain.InvalidSessionReflection,
            study_planning_application.StudyPlanReportContentInvalid,
            ValueError,
        ),
    ):
        code = status.HTTP_400_BAD_REQUEST

    elif isinstance(
        error,
        (
            application.StudyAccessDenied,
            domain.RoomModeratorRequired,
            domain.RoomOwnerRequired,
        ),
    ):
        code = status.HTTP_403_FORBIDDEN

    elif isinstance(
        error,
        (
            application.StudyRoomNotFound,
            application.StudyCatalogNotFound,
            application.StudySessionNotFound,
            application.StudySessionReflectionNotFound,
            application.StudyStudentNotFound,
            study_planning_application.StudyPlanReportTargetNotFound,
            domain.JoinRequestNotFound,
            domain.MemberNotFound,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        error,
        (
            DomainError,
            application.StudyPlanBlockUnavailable,
            study_planning_application.StudyPlanReportConflict,
        ),
    ):
        code = status.HTTP_409_CONFLICT
    else:
        raise error

    raise AppBaseException(
        message=str(error), success=False, status_code=code
    ) from error


def _actor(identity: TokenIdentity) -> application.ActorContext:
    return application.ActorContext(
        user_id=domain.UserId(identity.user_id),
        is_platform_admin=identity.role.value == "admin",
        is_student=identity.role is identity_domain.PlatformRole.USER,
        is_counselor=identity.role is identity_domain.PlatformRole.COUNSELOR,
    )


def _optional_actor(
    identity: TokenIdentity | None,
) -> application.ActorContext | None:
    return _actor(identity) if identity is not None else None


def _room_detail(view: application.RoomDetail) -> dtos.RoomDetailOut:
    return dtos.RoomDetailOut.model_validate(view, from_attributes=True)


def _room_detail_view(
    view: application.RoomDetailView,
    *,
    include_caller_context: bool,
) -> dtos.RoomDetailViewOut:
    payload: dict[str, object] = {
        "room_id": view.room_id,
        "name": view.name,
        "image": view.image,
        "description": view.description,
        "join_policy": view.join_policy,
        "capacity": view.capacity,
        "member_count": view.member_count,
        "invitation_code": view.invitation_code,
        "pending_join_request_count": view.pending_join_request_count,
    }
    if include_caller_context:
        payload["role"] = view.role
        if view.join_policy is domain.RoomJoinPolicy.APPROVAL_REQUIRED:
            payload["has_pending_join_request"] = view.has_pending_join_request
    return dtos.RoomDetailViewOut.model_validate(payload)


def _study_statistics(view: application.StudyStatisticsView) -> dtos.StudyStatisticsOut:
    if isinstance(view, application.WeeklyStudyStatisticsView):
        return dtos.WeeklyStudyStatisticsOut(
            period=dtos.StudyStatisticsPeriod.WEEKLY,
            total_minutes=view.total_minutes,
            items=[
                dtos.DailyStudyStatisticOut(
                    date=item.date,
                    study_minutes=item.study_minutes,
                )
                for item in view.items
            ],
        )
    return dtos.MonthlyStudyStatisticsOut(
        period=dtos.StudyStatisticsPeriod.MONTHLY,
        total_minutes=view.total_minutes,
        items=[
            dtos.MonthlyStudyStatisticOut(
                year=item.year,
                month=item.month,
                study_minutes=item.study_minutes,
            )
            for item in view.items
        ],
    )


@router.get(
    "/rooms",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.RoomPageOut],
    response_description="Discoverable study rooms retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The optional access token is invalid.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The query parameters are invalid.",
        }
    ),
)
async def discover_rooms(
    identity: Annotated[TokenIdentity | None, Depends(get_optional_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    text: Annotated[str | None, Query(max_length=255)] = None,
    join_policy: domain.RoomJoinPolicy | None = None,
    sort: application.RoomSort = application.RoomSort.NEWEST,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.RoomPageOut]:
    try:
        page = await query.discover_rooms(
            _optional_actor(identity),
            text=text,
            join_policy=join_policy,
            sort=sort,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study rooms retrieved.",
        data=dtos.RoomPageOut.model_validate(page, from_attributes=True),
    )


@router.post(
    "/rooms/names/query",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.RoomNamesQueryOut],
    response_description="Study room names retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_404_NOT_FOUND: "At least one study room was not found.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The room ID list is invalid.",
        }
    ),
)
async def query_room_names(
    payload: dtos.RoomNamesQueryIn,
    _: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
) -> HTTPResponse[dtos.RoomNamesQueryOut]:
    try:
        result = await query.get_room_names(tuple(payload.room_ids))
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study room names retrieved.",
        data=dtos.RoomNamesQueryOut.model_validate(result, from_attributes=True),
    )


@router.get(
    "/rooms/mine",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.MyRoomPageOut],
    response_description="Rooms with an active membership retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The query parameters are invalid.",
        }
    ),
)
async def list_my_rooms(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    text: Annotated[str | None, Query(max_length=255)] = None,
    sort: application.RoomSort = application.RoomSort.NEWEST,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.MyRoomPageOut]:
    try:
        page = await query.list_my_rooms(
            _actor(identity), text=text, sort=sort, cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="My study rooms retrieved.",
        data=dtos.MyRoomPageOut.model_validate(page, from_attributes=True),
    )


@router.post(
    "/rooms",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.CreateRoomOut],
    response_description="Study room created.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The room configuration is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The room payload is invalid.",
        }
    ),
)
async def create_room(
    payload: dtos.CreateRoomIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[dtos.CreateRoomOut]:
    try:
        result = await service.create(
            _actor(identity),
            application.CreateRoomCommand(
                name=payload.name,
                image=payload.image,
                description=payload.description,
                visibility=payload.visibility,
                join_policy=payload.join_policy,
                capacity=payload.capacity,
            ),
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Study room created.",
        data=dtos.CreateRoomOut.model_validate(result, from_attributes=True),
    )


@router.get(
    "/rooms/{room_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.RoomDetailViewOut],
    response_model_exclude_unset=True,
    response_description="Study room detail retrieved.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The optional access token is invalid.",
            status.HTTP_403_FORBIDDEN: "The room is not visible to the caller.",
            status.HTTP_404_NOT_FOUND: "The study room was not found.",
        }
    ),
)
async def get_room(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity | None, Depends(get_optional_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
) -> HTTPResponse[dtos.RoomDetailViewOut]:
    try:
        view = await query.get_room_view(room_id, _optional_actor(identity))
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study room retrieved.",
        data=_room_detail_view(view, include_caller_context=identity is not None),
    )


@router.patch(
    "/rooms/{room_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.RoomDetailOut],
    response_description="Study room configuration updated.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The room configuration is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The room payload is invalid.",
            status.HTTP_403_FORBIDDEN: "Room-owner permission is required.",
            status.HTTP_404_NOT_FOUND: "The study room was not found.",
            status.HTTP_409_CONFLICT: "The room state prevents this update.",
        }
    ),
)
async def edit_room(
    room_id: domain.RoomId,
    payload: dtos.EditRoomIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
) -> HTTPResponse[dtos.RoomDetailOut]:
    field_map = {
        "name": application.EditableRoomField.NAME,
        "image": application.EditableRoomField.IMAGE,
        "description": application.EditableRoomField.DESCRIPTION,
        "visibility": application.EditableRoomField.VISIBILITY,
        "join_policy": application.EditableRoomField.JOIN_POLICY,
        "capacity": application.EditableRoomField.CAPACITY,
    }
    actor = _actor(identity)
    try:
        await service.edit(
            actor,
            application.EditRoomCommand(
                room_id=room_id,
                fields=frozenset(field_map[name] for name in payload.model_fields_set),
                name=payload.name,
                image=payload.image,
                description=payload.description,
                visibility=payload.visibility,
                join_policy=payload.join_policy,
                capacity=payload.capacity,
            ),
        )
        view = await query.get_room(room_id, actor)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True, message="Study room updated.", data=_room_detail(view)
    )


@router.post(
    "/rooms/{room_id}/join",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.AdmissionOut],
    response_description="Room membership created or a join request created.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A student account is required to join a room.",
            status.HTTP_404_NOT_FOUND: "The study room was not found.",
            status.HTTP_409_CONFLICT: (
                "The room state, capacity, or existing membership or request "
                "prevents joining."
            ),
            status.HTTP_422_UNPROCESSABLE_CONTENT: "The room ID is invalid.",
        }
    ),
)
async def join_room(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[dtos.AdmissionOut]:
    try:
        result = await service.admit(
            _actor(identity),
            application.JoinRoomCommand(room_id=room_id),
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Study room join processed.",
        data=dtos.AdmissionOut.model_validate(result, from_attributes=True),
    )


@router.get(
    "/rooms/{room_id}/memberships",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.MembershipPageOut],
    response_description="Study room membership page retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Active room membership is required.",
            status.HTTP_404_NOT_FOUND: "The study room was not found.",
        }
    ),
)
async def list_memberships(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.MembershipPageOut]:
    try:
        page = await query.list_memberships(
            _actor(identity), room_id, cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Study room memberships retrieved.",
        data=dtos.MembershipPageOut.model_validate(page, from_attributes=True),
    )


@router.delete(
    "/rooms/{room_id}/memberships/me",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Caller left the study room.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_404_NOT_FOUND: "The room or membership was not found.",
            status.HTTP_409_CONFLICT: "The membership cannot be left in its current state.",
        }
    ),
)
async def leave_room(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[None]:
    try:
        await service.leave(_actor(identity), room_id)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(success=True, message="Study room left.", data=None)


@router.delete(
    "/rooms/{room_id}/memberships/{user_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Study room member removed.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Room-moderator permission is required.",
            status.HTTP_404_NOT_FOUND: "The room or membership was not found.",
            status.HTTP_409_CONFLICT: "The member cannot be removed.",
        }
    ),
)
async def remove_member(
    room_id: domain.RoomId,
    user_id: domain.UserId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[None]:
    try:
        await service.remove_member(_actor(identity), room_id, user_id)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(success=True, message="Study room member removed.", data=None)


@router.patch(
    "/rooms/{room_id}/memberships/{user_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Study room membership role updated.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Room-owner permission is required.",
            status.HTTP_404_NOT_FOUND: "The room or membership was not found.",
            status.HTTP_409_CONFLICT: "The requested role transition is not allowed.",
        }
    ),
)
async def change_member_role(
    room_id: domain.RoomId,
    user_id: domain.UserId,
    payload: dtos.MemberRoleIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[None]:
    try:
        await service.change_member_role(
            _actor(identity),
            application.ChangeMemberRoleCommand(
                room_id=room_id, user_id=user_id, role=payload.role
            ),
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(success=True, message="Membership role updated.", data=None)


@router.get(
    "/rooms/{room_id}/join-requests",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.JoinRequestPageOut],
    response_description="Pending join-request page retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Room-moderator permission is required.",
            status.HTTP_404_NOT_FOUND: "The study room was not found.",
        }
    ),
)
async def list_join_requests(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.JoinRequestPageOut]:
    try:
        page = await query.list_pending_requests(
            _actor(identity), room_id, cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Study room join requests retrieved.",
        data=dtos.JoinRequestPageOut.model_validate(page, from_attributes=True),
    )


@router.patch(
    "/rooms/{room_id}/join-requests/{request_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Pending join request accepted or rejected.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The decision input is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Room-moderator permission is required.",
            status.HTTP_404_NOT_FOUND: "The room or join request was not found.",
            status.HTTP_409_CONFLICT: "The join request cannot be decided in the current state.",
        }
    ),
)
async def decide_join_request(
    room_id: domain.RoomId,
    request_id: domain.JoinRequestId,
    payload: dtos.JoinRequestDecisionIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[None]:
    try:
        await service.decide_join_request(
            _actor(identity),
            application.ResolveJoinRequestCommand(
                room_id=room_id,
                request_id=request_id,
                decision=payload.decision,
            ),
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(success=True, message="Join request decided.", data=None)


@router.post(
    "/rooms/{room_id}/archive",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Study room archived.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Room-owner permission is required.",
            status.HTTP_404_NOT_FOUND: "The study room was not found.",
            status.HTTP_409_CONFLICT: "The room cannot be archived in its current state.",
        }
    ),
)
async def archive_room(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[None]:
    try:
        await service.archive(_actor(identity), room_id)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(success=True, message="Study room archived.", data=None)


@router.delete(
    "/rooms/{room_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Study room soft-deleted.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Platform-administrator permission is required.",
            status.HTTP_404_NOT_FOUND: "The study room was not found.",
            status.HTTP_409_CONFLICT: "The room cannot be deleted in its current state.",
        }
    ),
)
async def soft_delete_room(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[None]:
    try:
        await service.soft_delete(_actor(identity), room_id)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(success=True, message="Study room deleted.", data=None)


@router.post(
    "/rooms/{room_id}/sessions",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.SessionCreatedOut],
    response_description="Study session started.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A student account is required to start a session.",
            status.HTTP_404_NOT_FOUND: (
                "The room or learning-directory catalog item was not found."
            ),
            status.HTTP_409_CONFLICT: "A session cannot be started in the current state.",
            status.HTTP_422_UNPROCESSABLE_CONTENT: (
                "The session mode, duration, or request body is invalid."
            ),
        }
    ),
)
async def start_session(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.SessionService, Depends(dependencies.get_session_service)
    ],
    payload: dtos.StartSessionIn,
) -> HTTPResponse[dtos.SessionCreatedOut]:
    try:
        result = await service.start(
            _actor(identity),
            application.StartSessionCommand(
                room_id=room_id,
                mode=payload.mode,
                planned_duration_minutes=payload.planned_duration_minutes,
                catalog_id=payload.catalog_id,
                plan_block_id=payload.plan_block_id,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study session started.",
        data=dtos.SessionCreatedOut.model_validate(result, from_attributes=True),
    )


PROGRESS_QUERY_ERRORS = documented_errors(
    {
        status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
        status.HTTP_403_FORBIDDEN: "The caller cannot query this student's progress.",
    }
)


@router.post(
    "/planned-block-progress/query",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.PlannedBlockProgressQueryOut],
    response_description="Student planned-block progress calculated.",
    responses=PROGRESS_QUERY_ERRORS,
)
async def query_own_planned_block_progress(
    payload: dtos.PlannedBlockProgressQueryIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.PlannedBlockReportingService,
        Depends(dependencies.get_planned_block_reporting_service),
    ],
) -> HTTPResponse[dtos.PlannedBlockProgressQueryOut]:
    try:
        result = await service.query_own(_actor(identity), tuple(payload.block_ids))
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Planned-block progress calculated.",
        data=dtos.PlannedBlockProgressQueryOut.model_validate(
            result, from_attributes=True
        ),
    )


@router.post(
    "/students/{student_id}/planned-block-progress/query",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.PlannedBlockProgressQueryOut],
    response_description="Assigned student's planned-block progress calculated.",
    responses=PROGRESS_QUERY_ERRORS,
)
async def query_student_planned_block_progress(
    student_id: domain.UserId,
    payload: dtos.PlannedBlockProgressQueryIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.PlannedBlockReportingService,
        Depends(dependencies.get_planned_block_reporting_service),
    ],
) -> HTTPResponse[dtos.PlannedBlockProgressQueryOut]:
    try:
        result = await service.query_student(
            _actor(identity), student_id, tuple(payload.block_ids)
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Planned-block progress calculated.",
        data=dtos.PlannedBlockProgressQueryOut.model_validate(
            result, from_attributes=True
        ),
    )


@router.get(
    "/rooms/{room_id}/sessions/active",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ActiveRoomSessionSummaryOut],
    response_description="Active room session summary retrieved.",
    responses=documented_errors(
        {
            status.HTTP_404_NOT_FOUND: "The active study room was not found.",
        }
    ),
)
async def get_active_room_session_summary(
    room_id: domain.RoomId,
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
) -> HTTPResponse[dtos.ActiveRoomSessionSummaryOut]:
    try:
        summary = await query.get_active_room_session_summary(room_id)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Active room sessions retrieved.",
        data=dtos.ActiveRoomSessionSummaryOut.model_validate(
            summary, from_attributes=True
        ),
    )


@router.get(
    "/sessions/active",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.SessionOut | None],
    response_description="Active study session retrieved, or data is null when absent.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: (
                "A student account is required, or the caller cannot view the requested "
                "user's session."
            ),
        }
    ),
)
async def get_active_session(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.SessionService,
        Depends(dependencies.get_session_service),
    ],
    user_id: domain.UserId | None = None,
) -> HTTPResponse[dtos.SessionOut | None]:
    try:
        view = await service.get_active_session(_actor(identity), user_id=user_id)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Active study session retrieved.",
        data=(
            dtos.SessionOut.model_validate(view, from_attributes=True)
            if view is not None
            else None
        ),
    )


@router.post(
    "/sessions/{session_id}/complete",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.SessionCompletedOut],
    response_description="Study session completed.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: (
                "A student account is required, or the study session belongs to another user."
            ),
            status.HTTP_404_NOT_FOUND: "The study session was not found.",
            status.HTTP_409_CONFLICT: "The session cannot be completed in its current state.",
        }
    ),
)
async def complete_session(
    session_id: domain.SessionId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.SessionService, Depends(dependencies.get_session_service)
    ],
) -> HTTPResponse[dtos.SessionCompletedOut]:
    try:
        completed_session_id = await service.complete(_actor(identity), session_id)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Study session completed.",
        data=dtos.SessionCompletedOut(session_id=completed_session_id),
    )


@router.post(
    "/sessions/{session_id}/reflection",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.SessionReflectionCreatedOut],
    response_description="Study-session reflection created with its frontend question key.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The reflection lesson or subjects are invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: (
                "A student account is required, or the study session belongs to another user."
            ),
            status.HTTP_404_NOT_FOUND: "The study session was not found.",
            status.HTTP_409_CONFLICT: "A reflection cannot be submitted in the current state.",
        }
    ),
)
async def submit_session_reflection(
    session_id: domain.SessionId,
    payload: dtos.SubmitSessionReflectionIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.SessionService, Depends(dependencies.get_session_service)
    ],
) -> HTTPResponse[dtos.SessionReflectionCreatedOut]:
    try:
        result = await service.submit_reflection(
            _actor(identity),
            application.SubmitSessionReflectionCommand(
                session_id=session_id,
                lesson_key=payload.lesson_key,
                subject_keys=payload.subject_keys,
                custom_lesson=payload.custom_lesson,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study session reflection submitted.",
        data=dtos.SessionReflectionCreatedOut.model_validate(
            result, from_attributes=True
        ),
    )


@router.post(
    "/reflections/{reflection_id}/answer",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Study-session reflection answer recorded.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The answer key is invalid for the question.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: (
                "A student account is required, or the reflection belongs to another user."
            ),
            status.HTTP_404_NOT_FOUND: "The reflection was not found.",
            status.HTTP_409_CONFLICT: "The reflection was already answered.",
        }
    ),
)
async def answer_session_reflection(
    reflection_id: domain.ReflectionId,
    payload: dtos.AnswerSessionReflectionIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.SessionService, Depends(dependencies.get_session_service)
    ],
) -> HTTPResponse[None]:
    try:
        await service.answer_reflection(
            _actor(identity),
            application.AnswerSessionReflectionCommand(
                reflection_id=reflection_id,
                answer_key=payload.answer_key,
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True, message="Study session reflection answered.", data=None
    )


@router.get(
    "/statistics",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.StudyStatisticsOut],
    response_description="Authenticated student's study statistics retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The period query parameter is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "Only students can view their own study statistics.",
        }
    ),
)
async def get_my_study_statistics(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    period: application.StudyStatisticsPeriod = application.StudyStatisticsPeriod.WEEKLY,
) -> HTTPResponse[dtos.StudyStatisticsOut]:
    try:
        data = await query.get_study_statistics(_actor(identity), period=period)
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study statistics retrieved.",
        data=_study_statistics(data),
    )


@router.get(
    "/students/{student_id}/statistics",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.StudyStatisticsOut],
    response_description="Student's study statistics retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The period query parameter is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_404_NOT_FOUND: "The requested student was not found.",
        }
    ),
)
async def get_student_study_statistics(
    student_id: domain.UserId,
    _: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    period: application.StudyStatisticsPeriod = application.StudyStatisticsPeriod.WEEKLY,
) -> HTTPResponse[dtos.StudyStatisticsOut]:
    try:
        data = await query.get_student_study_statistics(
            student_id=student_id,
            period=period,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Student study statistics retrieved.",
        data=_study_statistics(data),
    )
