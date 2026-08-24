from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity.application import TokenIdentity
from src.shared.const import DomainError
from src.shared.entrypoint import AppBaseException, HTTPResponse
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
            application.UnknownOrInactiveCategories,
            domain.InvalidRoomConfiguration,
            domain.InvalidSessionReflection,
            domain.InvitationCodeRequired,
            ValueError,
        ),
    ):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(
        error,
        (
            application.StudyAccessDenied,
            domain.InvalidInvitationCode,
            domain.RoomModeratorRequired,
            domain.RoomOwnerRequired,
        ),
    ):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (
            application.StudyRoomNotFound,
            application.StudySessionNotFound,
            application.StudySessionReflectionNotFound,
            domain.JoinRequestNotFound,
            domain.MemberNotFound,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(error, DomainError):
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
    )


def _optional_actor(
    identity: TokenIdentity | None,
) -> application.ActorContext | None:
    return _actor(identity) if identity is not None else None


def _room_detail(view: application.RoomDetail) -> dtos.RoomDetailOut:
    return dtos.RoomDetailOut.model_validate(view, from_attributes=True)


@router.get("/rooms")
async def discover_rooms(
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    text: str | None = None,
    category_id: Annotated[list[domain.CategoryId] | None, Query()] = None,
    join_policy: domain.RoomJoinPolicy | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.RoomPageOut]:
    try:
        page = await query.discover_rooms(
            text=text,
            category_ids=frozenset(category_id or ()),
            join_policy=join_policy,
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


@router.post("/rooms", status_code=status.HTTP_201_CREATED)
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
                description=payload.description,
                visibility=payload.visibility,
                join_policy=payload.join_policy,
                capacity=payload.capacity,
                category_ids=payload.category_ids,
                closes_at=payload.closes_at,
            ),
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Study room created.",
        data=dtos.CreateRoomOut.model_validate(result, from_attributes=True),
    )


@router.get("/rooms/{room_id}")
async def get_room(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity | None, Depends(get_optional_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
) -> HTTPResponse[dtos.RoomDetailOut]:
    try:
        view = await query.get_room(room_id, _optional_actor(identity))
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True, message="Study room retrieved.", data=_room_detail(view)
    )


@router.patch("/rooms/{room_id}")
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
        "description": application.EditableRoomField.DESCRIPTION,
        "visibility": application.EditableRoomField.VISIBILITY,
        "join_policy": application.EditableRoomField.JOIN_POLICY,
        "capacity": application.EditableRoomField.CAPACITY,
        "closes_at": application.EditableRoomField.CLOSES_AT,
    }
    actor = _actor(identity)
    try:
        await service.edit(
            actor,
            application.EditRoomCommand(
                room_id=room_id,
                fields=frozenset(field_map[name] for name in payload.model_fields_set),
                name=payload.name,
                description=payload.description,
                visibility=payload.visibility,
                join_policy=payload.join_policy,
                capacity=payload.capacity,
                closes_at=payload.closes_at,
            ),
        )
        view = await query.get_room(room_id, actor)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True, message="Study room updated.", data=_room_detail(view)
    )


@router.post("/rooms/{room_id}/admissions", status_code=status.HTTP_201_CREATED)
async def admit_to_room(
    room_id: domain.RoomId,
    payload: dtos.AdmissionIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[application.RoomService, Depends(dependencies.get_room_service)],
) -> HTTPResponse[dtos.AdmissionOut]:
    try:
        result = await service.admit(
            _actor(identity),
            application.JoinRoomCommand(
                room_id=room_id, invitation_code=payload.invitation_code
            ),
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Study room admission processed.",
        data=dtos.AdmissionOut.model_validate(result, from_attributes=True),
    )


@router.get("/rooms/{room_id}/memberships")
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


@router.delete("/rooms/{room_id}/memberships/me")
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


@router.delete("/rooms/{room_id}/memberships/{user_id}")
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


@router.patch("/rooms/{room_id}/memberships/{user_id}")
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


@router.get("/rooms/{room_id}/join-requests")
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


@router.patch("/rooms/{room_id}/join-requests/{request_id}")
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


@router.post("/rooms/{room_id}/archive")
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


@router.delete("/rooms/{room_id}")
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


@router.post("/rooms/{room_id}/sessions", status_code=status.HTTP_201_CREATED)
async def start_session(
    room_id: domain.RoomId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.SessionService, Depends(dependencies.get_session_service)
    ],
) -> HTTPResponse[dtos.SessionCreatedOut]:
    try:
        session_id = await service.start(
            _actor(identity), application.StartSessionCommand(room_id=room_id)
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Study session started.",
        data=dtos.SessionCreatedOut(session_id=session_id),
    )


@router.get("/sessions")
async def list_sessions(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    user_id: domain.UserId | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.SessionPageOut]:
    try:
        page = await query.list_sessions(
            _actor(identity), user_id=user_id, cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse(
        success=True,
        message="Study sessions retrieved.",
        data=dtos.SessionPageOut.model_validate(page, from_attributes=True),
    )


@router.get("/sessions/active")
async def get_active_session(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.StudyQueryService,
        Depends(dependencies.get_study_query_service),
    ],
    user_id: domain.UserId | None = None,
) -> HTTPResponse[dtos.SessionOut | None]:
    try:
        view = await query.get_active_session(_actor(identity), user_id=user_id)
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


@router.post("/sessions/{session_id}/complete")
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


@router.post("/sessions/{session_id}/reflection")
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


@router.post("/reflections/{reflection_id}/answer")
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
