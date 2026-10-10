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
    elif isinstance(error, application.CounselorRelationsAccessDenied):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (application.CounselorInvitationNotFound, application.StudentNotEligible),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        error,
        (
            domain.StudentAlreadyAssigned,
            domain.PendingInvitationAlreadyExists,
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
    response_description="Counselor invitation created.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The invitation data is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A counselor or administrator account is required.",
            status.HTTP_404_NOT_FOUND: "The student is not eligible for invitation.",
            status.HTTP_409_CONFLICT: "The student is assigned or already has a pending invitation.",
        }
    ),
)
async def invite_student(
    payload: dtos.InviteStudentIn,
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
        invitation = await service.invite(
            domain.CounselorId(identity.user_id),
            application.InviteStudentCommand(
                student_id=domain.StudentId(payload.student_user_id)
            ),
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationOut](
        success=True,
        message="Student invitation created.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.get(
    "/invitations/sent",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationPageOut],
    response_description="Pending sent invitations retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A counselor or administrator account is required.",
        }
    ),
)
async def list_sent_invitations(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.InvitationPageOut]:
    _require_any_role(
        identity,
        identity_domain.PlatformRole.COUNSELOR,
        identity_domain.PlatformRole.ADMIN,
    )
    try:
        page = await query.list_sent(
            domain.CounselorId(identity.user_id), cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationPageOut](
        success=True,
        message="Pending sent invitations retrieved.",
        data=dtos.InvitationPageOut.model_validate(page, from_attributes=True),
    )


@router.get(
    "/invitations/received",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationPageOut],
    response_description="Pending received invitations retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The pagination cursor is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "A student account is required.",
        }
    ),
)
async def list_received_invitations(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.InvitationPageOut]:
    _require_any_role(identity, identity_domain.PlatformRole.USER)
    try:
        page = await query.list_received(
            domain.StudentId(identity.user_id), cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationPageOut](
        success=True,
        message="Pending received invitations retrieved.",
        data=dtos.InvitationPageOut.model_validate(page, from_attributes=True),
    )


@router.post(
    "/invitations/{invitation_id}/accept",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationOut],
    response_description="Counselor invitation accepted.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The invitation state is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot accept this invitation.",
            status.HTTP_404_NOT_FOUND: "The invitation was not found.",
            status.HTTP_409_CONFLICT: "The invitation can no longer be accepted.",
        }
    ),
)
async def accept_invitation(
    invitation_id: domain.InvitationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_any_role(identity, identity_domain.PlatformRole.USER)
    try:
        invitation = await service.accept(
            domain.StudentId(identity.user_id), invitation_id
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationOut](
        success=True,
        message="Counselor invitation accepted.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.post(
    "/invitations/{invitation_id}/reject",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationOut],
    response_description="Counselor invitation rejected.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The invitation state is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot reject this invitation.",
            status.HTTP_404_NOT_FOUND: "The invitation was not found.",
            status.HTTP_409_CONFLICT: "The invitation can no longer be rejected.",
        }
    ),
)
async def reject_invitation(
    invitation_id: domain.InvitationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_any_role(identity, identity_domain.PlatformRole.USER)
    try:
        invitation = await service.reject(
            domain.StudentId(identity.user_id), invitation_id
        )
    except Exception as error:
        _raise_http(error)

    return HTTPResponse[dtos.InvitationOut](
        success=True,
        message="Counselor invitation rejected.",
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
