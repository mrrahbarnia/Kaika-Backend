from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import (
    AppBaseException,
    HTTPErrorResponse,
    HTTPResponse,
    HTTPValidationErrorResponse,
    documented_errors,
)
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/counselor-relations", tags=["counselor-relations"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, (domain.InvalidCounselorRelation, ValueError)):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.InvalidStudentGradeFilter):
        code = status.HTTP_422_UNPROCESSABLE_CONTENT
    elif isinstance(
        error,
        (
            application.CounselorRelationsAccessDenied,
            application.StudentNotEligible,
        ),
    ):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (
            application.CounselorNotEligible,
            application.StudentInvitationNotFound,
            domain.StudentNotAssigned,
            application.StudentNotAssignedToCounselor,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND

    elif isinstance(
        error,
        (
            domain.StudentAlreadyAssigned,
            domain.PendingInvitationAlreadyExists,
            domain.MaxPendingInvitationsReached,
            domain.InvitationDecisionNotAllowed,
        ),
    ):
        code = status.HTTP_409_CONFLICT
    else:
        raise error
    raise AppBaseException(
        message=str(error), success=False, status_code=code
    ) from error


def _require_any_role(
    identity: TokenIdentity, *roles: identity_domain.PlatformRole
) -> None:
    if identity.role not in roles:
        _raise_http(application.CounselorRelationsAccessDenied())


@router.post(
    "/invitations",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.InvitationOut],
    response_description="Student invitation sent to the counselor.",
    summary="Invite a counselor",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The invitation data is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "An eligible student account is required.",
            status.HTTP_404_NOT_FOUND: "The counselor is not eligible for invitation.",
            status.HTTP_409_CONFLICT: "The student is assigned, already invited this counselor, or reached max pending invitations.",
        }
    )
    | {
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": HTTPErrorResponse | HTTPValidationErrorResponse,
            "description": "The request body failed validation.",
        }
    },
)
async def invite_counselor(
    payload: dtos.InviteCounselorIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_any_role(identity, identity_domain.PlatformRole.USER)
    try:
        invitation = await service.invite(
            domain.StudentId(identity.user_id),
            application.InviteCounselorCommand(
                counselor_id=domain.CounselorId(payload.counselor_user_id)
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationOut](
        success=True,
        message="Counselor invitation created.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.get(
    "/invitations/sent",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationPageOut],
    response_description="Sent invitations retrieved.",
    summary="List sent counselor invitations",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A student account is required.",
        }
    )
    | {
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": HTTPErrorResponse | HTTPValidationErrorResponse,
            "description": "The query parameters failed validation.",
        }
    },
)
async def list_sent_invitations(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
    invitation_status: Annotated[
        domain.InvitationStatus | None,
        Query(
            alias="status",
            description=(
                "Optional invitation lifecycle status. Omit to include all statuses."
            ),
        ),
    ] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.InvitationPageOut]:
    _require_any_role(identity, identity_domain.PlatformRole.USER)
    try:
        page = await query.list_sent(
            domain.StudentId(identity.user_id),
            status=invitation_status,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationPageOut](
        success=True,
        message="Sent invitations retrieved.",
        data=dtos.InvitationPageOut.model_validate(page, from_attributes=True),
    )


@router.get(
    "/invitations/received",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.ReceivedInvitationPageOut],
    response_description="Received invitations retrieved.",
    summary="List received student invitations",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A counselor or administrator account is required.",
        }
    )
    | {
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": HTTPErrorResponse | HTTPValidationErrorResponse,
            "description": "The query parameters failed validation.",
        }
    },
)
async def list_received_invitations(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
    invitation_status: Annotated[
        domain.InvitationStatus | None,
        Query(
            alias="status",
            description=(
                "Optional invitation lifecycle status. Omit to include all "
                "statuses. Keep this and the text filter unchanged when following "
                "a pagination cursor."
            ),
        ),
    ] = None,
    text: Annotated[
        str | None,
        Query(
            max_length=255,
            description=(
                "Persian-aware substring filter over the student's current "
                "projected full name."
            ),
        ),
    ] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.ReceivedInvitationPageOut]:
    _require_any_role(
        identity,
        identity_domain.PlatformRole.COUNSELOR,
        identity_domain.PlatformRole.ADMIN,
    )
    try:
        page = await query.list_received(
            domain.CounselorId(identity.user_id),
            status=invitation_status,
            text=text,
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.ReceivedInvitationPageOut](
        success=True,
        message="Received invitations retrieved.",
        data=dtos.ReceivedInvitationPageOut.model_validate(page, from_attributes=True),
    )


@router.post(
    "/invitations/{invitation_id}/accept",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationOut],
    response_description="Student invitation accepted.",
    summary="Accept a student invitation",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The invitation state is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "An addressed counselor or administrator is required.",
            status.HTTP_404_NOT_FOUND: "The invitation was not found.",
            status.HTTP_409_CONFLICT: "The invitation can no longer be accepted.",
        }
    )
    | {
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": HTTPErrorResponse | HTTPValidationErrorResponse,
            "description": "The invitation ID failed validation.",
        }
    },
)
async def accept_invitation(
    invitation_id: domain.InvitationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_any_role(
        identity,
        identity_domain.PlatformRole.COUNSELOR,
        identity_domain.PlatformRole.ADMIN,
    )
    try:
        invitation = await service.accept(
            domain.CounselorId(identity.user_id), invitation_id
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationOut](
        success=True,
        message="Student invitation accepted.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.post(
    "/invitations/{invitation_id}/reject",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationOut],
    response_description="Student invitation rejected.",
    summary="Reject a student invitation",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The invitation state is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "An addressed counselor or administrator is required.",
            status.HTTP_404_NOT_FOUND: "The invitation was not found.",
            status.HTTP_409_CONFLICT: "The invitation can no longer be rejected.",
        }
    )
    | {
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": HTTPErrorResponse | HTTPValidationErrorResponse,
            "description": "The invitation ID failed validation.",
        }
    },
)
async def reject_invitation(
    invitation_id: domain.InvitationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_any_role(
        identity,
        identity_domain.PlatformRole.COUNSELOR,
        identity_domain.PlatformRole.ADMIN,
    )
    try:
        invitation = await service.reject(
            domain.CounselorId(identity.user_id), invitation_id
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationOut](
        success=True,
        message="Student invitation rejected.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.post(
    "/invitations/{invitation_id}/cancel",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationOut],
    response_description="Student invitation cancelled.",
    summary="Cancel a pending student invitation",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The invitation state is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A student account is required.",
            status.HTTP_404_NOT_FOUND: "The invitation was not found.",
            status.HTTP_409_CONFLICT: "The invitation is not in a cancellable state.",
        }
    )
    | {
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": HTTPErrorResponse | HTTPValidationErrorResponse,
            "description": "The invitation ID failed validation.",
        }
    },
)
async def cancel_invitation(
    invitation_id: domain.InvitationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_any_role(identity, identity_domain.PlatformRole.USER)
    try:
        invitation = await service.cancel(
            domain.StudentId(identity.user_id), invitation_id
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationOut](
        success=True,
        message="Counselor invitation cancelled.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.get(
    "/students",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.AssignmentPageOut],
    response_description="Assigned students retrieved.",
    summary="List assigned students",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A counselor or administrator account is required.",
        }
    )
    | {
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": HTTPErrorResponse | HTTPValidationErrorResponse,
            "description": (
                "One or more grade filters are invalid, or request validation failed."
            ),
        }
    },
)
async def list_students(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
    text: Annotated[
        str | None,
        Query(
            max_length=255,
            description="Persian-aware substring filter over the projected full name.",
        ),
    ] = None,
    grade_ids: Annotated[
        list[UUID] | None,
        Query(
            description=(
                "Repeatable active Learning Directory grade IDs; students matching "
                "any supplied grade are returned."
            )
        ),
    ] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.AssignmentPageOut]:
    _require_any_role(
        identity,
        identity_domain.PlatformRole.COUNSELOR,
        identity_domain.PlatformRole.ADMIN,
    )
    try:
        page = await query.list_students(
            domain.CounselorId(identity.user_id),
            text=text,
            grade_ids=frozenset(grade_ids or ()),
            cursor=cursor,
            limit=limit,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.AssignmentPageOut](
        success=True,
        message="Assigned students retrieved.",
        data=dtos.AssignmentPageOut.model_validate(page, from_attributes=True),
    )


@router.get(
    "/counselor",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.StudentCounselorOut],
    response_description="Counselor assignment status retrieved.",
    summary="Get counselor assignment status",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A student account is required.",
        }
    ),
)
async def get_counselor(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
) -> HTTPResponse[dtos.StudentCounselorOut]:
    _require_any_role(identity, identity_domain.PlatformRole.USER)
    try:
        view = await query.get_student_counselor(domain.StudentId(identity.user_id))
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.StudentCounselorOut](
        success=True,
        message="Counselor assignment status retrieved.",
        data=dtos.StudentCounselorOut.model_validate(view, from_attributes=True),
    )


@router.delete(
    "/counselor",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Counselor relation disconnected.",
    summary="Disconnect assigned counselor",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A student account is required.",
            status.HTTP_404_NOT_FOUND: "No counselor is currently assigned.",
        }
    ),
)
async def disconnect_counselor(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[None]:
    _require_any_role(identity, identity_domain.PlatformRole.USER)
    try:
        await service.disconnect_by_student(domain.StudentId(identity.user_id))
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[None](
        success=True,
        message="Counselor relation disconnected.",
        data=None,
    )


@router.delete(
    "/students/{student_id}",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Counselor relation disconnected.",
    summary="Disconnect assigned student",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: (
                "A counselor or administrator account is required."
            ),
            status.HTTP_404_NOT_FOUND: (
                "The student is not assigned to this counselor."
            ),
        }
    )
    | {
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": HTTPErrorResponse | HTTPValidationErrorResponse,
            "description": "The student ID failed validation.",
        }
    },
)
async def disconnect_student(
    student_id: domain.StudentId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[None]:
    _require_any_role(
        identity,
        identity_domain.PlatformRole.COUNSELOR,
        identity_domain.PlatformRole.ADMIN,
    )
    try:
        await service.disconnect_by_counselor(
            counselor_id=domain.CounselorId(identity.user_id),
            student_id=student_id,
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[None](
        success=True,
        message="Counselor relation disconnected.",
        data=None,
    )
