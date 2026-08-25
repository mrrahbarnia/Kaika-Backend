from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Query, status

from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.shared.entrypoint import AppBaseException, HTTPResponse
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

router = APIRouter(prefix="/v1/counselor-relations", tags=["counselor-relations"])


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, (domain.InvalidCounselorRelation, ValueError)):
        code = status.HTTP_400_BAD_REQUEST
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


def _require_role(identity: TokenIdentity, role: identity_domain.PlatformRole) -> None:
    if identity.role is not role:
        _raise_http(application.CounselorRelationsAccessDenied())


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
async def invite_student(
    payload: dtos.InviteStudentIn,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_role(identity, identity_domain.PlatformRole.COUNSELOR)
    try:
        invitation = await service.invite(
            domain.CounselorId(identity.user_id),
            application.InviteStudentCommand(
                student_id=domain.StudentId(payload.student_user_id)
            ),
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Student invitation created.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.get("/invitations/sent")
async def list_sent_invitations(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.InvitationPageOut]:
    _require_role(identity, identity_domain.PlatformRole.COUNSELOR)
    try:
        page = await query.list_sent(
            domain.CounselorId(identity.user_id), cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Pending sent invitations retrieved.",
        data=dtos.InvitationPageOut.model_validate(page, from_attributes=True),
    )


@router.get("/invitations/received")
async def list_received_invitations(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.InvitationPageOut]:
    _require_role(identity, identity_domain.PlatformRole.USER)
    try:
        page = await query.list_received(
            domain.StudentId(identity.user_id), cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Pending received invitations retrieved.",
        data=dtos.InvitationPageOut.model_validate(page, from_attributes=True),
    )


@router.post("/invitations/{invitation_id}/accept")
async def accept_invitation(
    invitation_id: domain.InvitationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_role(identity, identity_domain.PlatformRole.USER)
    try:
        invitation = await service.accept(
            domain.StudentId(identity.user_id), invitation_id
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Counselor invitation accepted.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.post("/invitations/{invitation_id}/reject")
async def reject_invitation(
    invitation_id: domain.InvitationId,
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.CounselorRelationService, Depends(dependencies.get_service)
    ],
) -> HTTPResponse[dtos.InvitationOut]:
    _require_role(identity, identity_domain.PlatformRole.USER)
    try:
        invitation = await service.reject(
            domain.StudentId(identity.user_id), invitation_id
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Counselor invitation rejected.",
        data=dtos.InvitationOut.model_validate(invitation, from_attributes=True),
    )


@router.get("/students")
async def list_students(
    identity: Annotated[TokenIdentity, Depends(get_token_payload)],
    query: Annotated[
        application.CounselorRelationQueryService,
        Depends(dependencies.get_query_service),
    ],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> HTTPResponse[dtos.AssignmentPageOut]:
    _require_role(identity, identity_domain.PlatformRole.COUNSELOR)
    try:
        page = await query.list_students(
            domain.CounselorId(identity.user_id), cursor=cursor, limit=limit
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Assigned students retrieved.",
        data=dtos.AssignmentPageOut.model_validate(page, from_attributes=True),
    )
