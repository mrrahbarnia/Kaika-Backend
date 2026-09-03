from typing import Annotated, Literal, NoReturn
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Response, status
from redis.exceptions import RedisError
from uuid6 import uuid7

from src.core.config import ENVS
from src.shared.entrypoint import AppBaseException, HTTPResponse, documented_errors
from src.shared.entrypoint.dependencies import get_token_payload

from .... import application, domain
from . import dependencies, dtos

auth_router = APIRouter(prefix="/auth", tags=["auth"])
user_router = APIRouter(prefix="/users", tags=["users"])

_CHALLENGE_COOKIE = "otp_challenge"
_REGISTRATION_CHALLENGE_COOKIE = "registration_otp_challenge"
_REGISTRATION_COOKIE = "registration_session"
_REFRESH_COOKIE = "refresh_token"


def _cookie_path(suffix: str) -> str:
    prefix = ENVS.FASTAPI.ENDPOINT_PREFIX.rstrip("/")
    return f"{prefix}{suffix}" or "/"


def _registration_next_action(
    value: application.RegistrationNextAction,
) -> Literal["verify_phone", "complete_profile"]:
    if value is application.RegistrationNextAction.VERIFY_PHONE:
        return "verify_phone"
    return "complete_profile"


def _set_challenge_cookie(
    response: Response, challenge_id: domain.OtpChallengeId
) -> None:
    response.set_cookie(
        key=_CHALLENGE_COOKIE,
        value=str(challenge_id),
        httponly=True,
        secure=ENVS.OTP.CHALLENGE_COOKIE_SECURE,
        samesite=ENVS.OTP.CHALLENGE_COOKIE_SAME_SITE,
        max_age=ENVS.OTP.TTL_SECONDS,
        path=_cookie_path("/auth/otp"),
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=_REFRESH_COOKIE,
        value=token,
        httponly=True,
        secure=ENVS.JWT.REFRESH_TOKEN_SECURE,
        samesite=ENVS.JWT.REFRESH_TOKEN_SAME_SITE,
        max_age=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY * 24 * 60 * 60,
        path=_cookie_path("/auth"),
    )


def _set_registration_challenge_cookie(
    response: Response, challenge_id: domain.OtpChallengeId
) -> None:
    response.set_cookie(
        key=_REGISTRATION_CHALLENGE_COOKIE,
        value=str(challenge_id),
        httponly=True,
        secure=ENVS.OTP.CHALLENGE_COOKIE_SECURE,
        samesite=ENVS.OTP.CHALLENGE_COOKIE_SAME_SITE,
        max_age=ENVS.OTP.TTL_SECONDS,
        path=_cookie_path("/auth/registration"),
    )


def _set_registration_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=_REGISTRATION_COOKIE,
        value=token,
        httponly=True,
        secure=ENVS.JWT.REFRESH_TOKEN_SECURE,
        samesite=ENVS.JWT.REFRESH_TOKEN_SAME_SITE,
        max_age=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY * 24 * 60 * 60,
        path=_cookie_path("/auth/registration"),
    )


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(
        error,
        (domain.InvalidPassword, domain.InvalidPhoneNumber, domain.InvalidUserData),
    ):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.UserAlreadyExists):
        code = status.HTTP_409_CONFLICT
    elif isinstance(error, application.InvalidInvitationCode):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.AuthenticationFailed):
        code = status.HTTP_401_UNAUTHORIZED
    elif isinstance(error, application.IdentityAccessDenied):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(error, application.StudentNotFound):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(error, application.ActivationRequired):
        code = status.HTTP_403_FORBIDDEN
    elif isinstance(error, application.RegistrationAuthenticationRequired):
        code = status.HTTP_401_UNAUTHORIZED
    elif isinstance(error, application.RegistrationStateConflict):
        code = status.HTTP_409_CONFLICT
    elif isinstance(error, application.InvalidOTP):
        code = status.HTTP_400_BAD_REQUEST
    elif isinstance(error, application.OTPRateLimited):
        code = status.HTTP_429_TOO_MANY_REQUESTS
    elif isinstance(error, (application.OTPUnavailable, RedisError)):
        code = status.HTTP_503_SERVICE_UNAVAILABLE
    else:
        raise error
    raise AppBaseException(
        message=str(error),
        success=False,
        status_code=code,
    ) from error


@auth_router.post(
    "/registration/start",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=HTTPResponse[dtos.RegistrationProgressOut],
    response_description="Registration started or securely resumed.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The phone number or password is invalid.",
            status.HTTP_409_CONFLICT: "The supplied credentials belong to an active account.",
            status.HTTP_429_TOO_MANY_REQUESTS: "The OTP resend limit was reached.",
            status.HTTP_503_SERVICE_UNAVAILABLE: "The OTP service is unavailable.",
        }
    ),
)
async def start_registration(
    payload: dtos.StartRegistrationIn,
    response: Response,
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
) -> HTTPResponse[dtos.RegistrationProgressOut]:
    try:
        progress = await service.start_registration(
            application.StartRegistrationCommand(
                phone_number=payload.phone_number,
                password=payload.password,
            )
        )
    except Exception as error:
        _raise_http(error)
    if progress.challenge_id is not None:
        _set_registration_challenge_cookie(response, progress.challenge_id)
    if progress.registration_token is not None:
        _set_registration_cookie(response, progress.registration_token)
    return HTTPResponse(
        success=True,
        message="Registration request accepted.",
        data=dtos.RegistrationProgressOut(
            next_action=_registration_next_action(progress.next_action),
            password_updated=progress.password_updated,
        ),
    )


@auth_router.post(
    "/registration/otp/verify",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.RegistrationProgressOut],
    response_description="Phone verified and profile completion authorized.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The OTP challenge or code is invalid or expired.",
            status.HTTP_429_TOO_MANY_REQUESTS: "OTP verification attempts are exhausted.",
            status.HTTP_503_SERVICE_UNAVAILABLE: "The OTP service is unavailable.",
        }
    ),
)
async def verify_registration_otp(
    payload: dtos.VerifyOTPIn,
    response: Response,
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
    challenge_cookie: Annotated[
        str | None, Cookie(alias=_REGISTRATION_CHALLENGE_COOKIE)
    ] = None,
) -> HTTPResponse[dtos.RegistrationProgressOut]:
    if challenge_cookie is None:
        _raise_http(application.InvalidOTP())
    try:
        progress = await service.verify_registration_otp(
            challenge_id=domain.OtpChallengeId(UUID(challenge_cookie)),
            code=payload.code,
        )
    except Exception as error:
        if isinstance(error, ValueError):
            _raise_http(application.InvalidOTP())
        _raise_http(error)
    if progress.registration_token is None:
        raise RuntimeError("verified registration did not produce a session")
    _set_registration_cookie(response, progress.registration_token)
    response.delete_cookie(
        key=_REGISTRATION_CHALLENGE_COOKIE,
        path=_cookie_path("/auth/registration"),
        httponly=True,
        secure=ENVS.OTP.CHALLENGE_COOKIE_SECURE,
        samesite=ENVS.OTP.CHALLENGE_COOKIE_SAME_SITE,
    )
    return HTTPResponse(
        success=True,
        message="Phone verified successfully.",
        data=dtos.RegistrationProgressOut(
            next_action=_registration_next_action(progress.next_action),
            password_updated=progress.password_updated,
        ),
    )


@auth_router.get(
    "/registration/current",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.RegistrationProgressOut],
    response_description="Current authenticated registration progress.",
    responses=documented_errors(
        {status.HTTP_401_UNAUTHORIZED: "A valid registration session is required."}
    ),
)
async def current_registration(
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
    registration_cookie: Annotated[
        str | None, Cookie(alias=_REGISTRATION_COOKIE)
    ] = None,
) -> HTTPResponse[dtos.RegistrationProgressOut]:
    if registration_cookie is None:
        _raise_http(application.RegistrationAuthenticationRequired())
    try:
        progress = await service.get_registration_progress(registration_cookie)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Registration progress retrieved.",
        data=dtos.RegistrationProgressOut(
            next_action=_registration_next_action(progress.next_action),
            password_updated=False,
        ),
    )


@auth_router.put(
    "/registration/profile",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.CompleteRegistrationOut],
    response_description="Profile completed, account activated, and tokens issued.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The profile or referral data is invalid.",
            status.HTTP_401_UNAUTHORIZED: "A valid registration session is required.",
            status.HTTP_409_CONFLICT: "Registration is not ready for profile completion.",
        }
    ),
)
async def complete_registration(
    payload: dtos.CompleteRegistrationIn,
    response: Response,
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
    registration_cookie: Annotated[
        str | None, Cookie(alias=_REGISTRATION_COOKIE)
    ] = None,
) -> HTTPResponse[dtos.CompleteRegistrationOut]:
    if registration_cookie is None:
        _raise_http(application.RegistrationAuthenticationRequired())
    role = (
        domain.PlatformRole.USER
        if payload.role == "student"
        else domain.PlatformRole.COUNSELOR
    )
    try:
        result = await service.complete_registration(
            application.CompleteRegistrationCommand(
                registration_token=registration_cookie,
                avatar=payload.avatar,
                first_name=payload.first_name,
                last_name=payload.last_name,
                role=role,
                education_level=payload.education_level,
                grade_level=payload.grade_level,
                referral_code=payload.referral_code,
            )
        )
    except Exception as error:
        _raise_http(error)
    _set_refresh_cookie(response, result.tokens.refresh_token)
    response.delete_cookie(
        key=_REGISTRATION_COOKIE,
        path=_cookie_path("/auth/registration"),
        httponly=True,
        secure=ENVS.JWT.REFRESH_TOKEN_SECURE,
        samesite=ENVS.JWT.REFRESH_TOKEN_SAME_SITE,
    )
    return HTTPResponse(
        success=True,
        message="Registration completed successfully.",
        data=dtos.CompleteRegistrationOut(
            user_id=result.user_id,
            access_token=result.tokens.access_token,
        ),
    )


@auth_router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=HTTPResponse[dtos.RegisterOut],
    response_description="Account registered and OTP challenge created.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "Registration data or referral code is invalid.",
            status.HTTP_409_CONFLICT: "An account with this phone number already exists.",
        }
    ),
)
async def register(
    payload: dtos.RegisterIn,
    response: Response,
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
) -> HTTPResponse[dtos.RegisterOut]:
    try:
        result = await service.register(
            application.RegisterCommand(
                first_name=payload.first_name,
                last_name=payload.last_name,
                phone_number=payload.phone_number,
                password=payload.password,
                role=domain.PlatformRole(payload.role),
                referral_code=payload.referral_code,
            )
        )
    except Exception as error:
        _raise_http(error)

    _set_challenge_cookie(response, result.challenge_id)

    return HTTPResponse(
        success=True,
        message="Registered successfully. OTP delivery is pending.",
        data=dtos.RegisterOut(user_id=result.user_id),
    )


@auth_router.post(
    "/otp/verify",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.VerifyOTPOut],
    response_description="OTP verified and account activated.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The OTP challenge or code is invalid or expired.",
            status.HTTP_429_TOO_MANY_REQUESTS: "OTP verification attempts are exhausted.",
            status.HTTP_503_SERVICE_UNAVAILABLE: "The OTP service is unavailable.",
        }
    ),
)
async def verify_otp(
    payload: dtos.VerifyOTPIn,
    response: Response,
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
    challenge_cookie: Annotated[str | None, Cookie(alias=_CHALLENGE_COOKIE)] = None,
) -> HTTPResponse[dtos.VerifyOTPOut]:
    # curl --request POST \
    # --url http://localhost:8000/auth/otp/verify \
    # --header 'Content-Type: application/json' \
    # --header 'Cookie: otp_challenge=YOUR_CHALLENGE_UUID' \
    # --data '{"code":"YOUR_OTP_CODE"}'
    if challenge_cookie is None:
        _raise_http(application.InvalidOTP("invalid or expired OTP"))

    try:
        challenge_id = domain.OtpChallengeId(UUID(challenge_cookie))
        user_id = await service.verify_otp(
            challenge_id=challenge_id,
            code=payload.code,
        )
    except Exception as error:
        if isinstance(error, ValueError):
            _raise_http(application.InvalidOTP("invalid or expired OTP"))
        _raise_http(error)

    response.delete_cookie(
        key=_CHALLENGE_COOKIE,
        path=_cookie_path("/auth/otp"),
        httponly=True,
        secure=ENVS.OTP.CHALLENGE_COOKIE_SECURE,
        samesite=ENVS.OTP.CHALLENGE_COOKIE_SAME_SITE,
    )

    return HTTPResponse(
        success=True,
        message="Account activated successfully.",
        data=dtos.VerifyOTPOut(user_id=user_id),
    )


@auth_router.post(
    "/otp/resend",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=HTTPResponse[None],
    response_description="OTP resend request accepted without revealing account state.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The phone number is invalid.",
            status.HTTP_429_TOO_MANY_REQUESTS: "The OTP resend limit was reached.",
            status.HTTP_503_SERVICE_UNAVAILABLE: "The OTP service is unavailable.",
        }
    ),
)
async def resend_otp(
    payload: dtos.ResendOTPIn,
    response: Response,
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
) -> HTTPResponse[None]:
    try:
        challenge_id = await service.resend_otp(payload.phone_number)
    except Exception as error:
        _raise_http(error)

    # A decoy challenge preserves the same response/cookie shape for unknown or
    # already-active accounts and expires naturally without Redis state.
    _set_challenge_cookie(
        response,
        challenge_id or domain.OtpChallengeId(uuid7()),
    )

    return HTTPResponse(
        success=True,
        message="If an eligible account exists, a new OTP will be delivered.",
        data=None,
    )


@auth_router.post(
    "/login",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.LoginOut],
    response_description="Authenticated with an access token and refresh cookie.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The supplied phone number is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The credentials are invalid.",
            status.HTTP_403_FORBIDDEN: "The account must be activated before login.",
        }
    ),
)
async def login(
    payload: dtos.LoginIn,
    response: Response,
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
) -> HTTPResponse[dtos.LoginOut]:
    try:
        result = await service.login(
            application.LoginCommand(
                phone_number=payload.phone_number,
                password=payload.password,
            )
        )
    except Exception as error:
        _raise_http(error)

    _set_refresh_cookie(response, result.refresh_token)

    return HTTPResponse(
        success=True,
        message="Logged in successfully.",
        data=dtos.LoginOut(access_token=result.access_token),
    )


@auth_router.post(
    "/refresh",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.RefreshOut],
    response_description="Access token refreshed and refresh cookie rotated.",
    responses=documented_errors(
        {
            status.HTTP_401_UNAUTHORIZED: "The refresh token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "The account must be activated.",
        }
    ),
)
async def refresh_tokens(
    response: Response,
    service: Annotated[application.AuthService, Depends(dependencies.get_auth_service)],
    refresh_token: Annotated[str | None, Cookie(alias=_REFRESH_COOKIE)] = None,
) -> HTTPResponse[dtos.RefreshOut]:
    if refresh_token is None:
        _raise_http(application.AuthenticationFailed("invalid credentials"))

    try:
        result = await service.refresh(refresh_token)
    except Exception as error:
        _raise_http(error)

    _set_refresh_cookie(response, result.refresh_token)

    return HTTPResponse(
        success=True,
        message="Tokens refreshed successfully.",
        data=dtos.RefreshOut(access_token=result.access_token),
    )


@auth_router.post(
    "/logout",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[None],
    response_description="Refresh cookie removed.",
    responses=documented_errors(
        {status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid."},
        validation=False,
    ),
)
async def logout(
    response: Response,
    _: Annotated[application.TokenIdentity, Depends(get_token_payload)],
) -> HTTPResponse[None]:
    response.delete_cookie(
        key=_REFRESH_COOKIE,
        path=_cookie_path("/auth"),
        httponly=True,
        secure=ENVS.JWT.REFRESH_TOKEN_SECURE,
        samesite=ENVS.JWT.REFRESH_TOKEN_SAME_SITE,
    )

    return HTTPResponse(
        success=True,
        message="Logged out successfully.",
        data=None,
    )


@user_router.get(
    "/me/invitation",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.InvitationSummaryOut],
    response_description="Invitation code and activated-invite count retrieved.",
    responses=documented_errors(
        {status.HTTP_401_UNAUTHORIZED: "The access token or account is invalid."},
        validation=False,
    ),
)
async def get_my_invitation(
    identity: Annotated[application.TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.IdentityQueryService,
        Depends(dependencies.get_identity_query_service),
    ],
) -> HTTPResponse[dtos.InvitationSummaryOut]:
    try:
        summary = await service.get_invitation_summary(user_id=identity.user_id)
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Invitation details retrieved.",
        data=dtos.InvitationSummaryOut(
            invitation_code=str(summary.invitation_code),
            activated_invite_count=summary.activated_invite_count,
        ),
    )


@user_router.post(
    "/lookup",
    status_code=status.HTTP_200_OK,
    response_model=HTTPResponse[dtos.StudentLookupOut],
    response_description="Eligible student identity retrieved.",
    responses=documented_errors(
        {
            status.HTTP_400_BAD_REQUEST: "The phone number is invalid.",
            status.HTTP_401_UNAUTHORIZED: "The access token is missing or invalid.",
            status.HTTP_403_FORBIDDEN: "The caller cannot perform student lookup.",
            status.HTTP_404_NOT_FOUND: "No eligible active student was found.",
        }
    ),
)
async def lookup_student(
    payload: dtos.StudentLookupIn,
    identity: Annotated[application.TokenIdentity, Depends(get_token_payload)],
    service: Annotated[
        application.IdentityQueryService,
        Depends(dependencies.get_identity_query_service),
    ],
) -> HTTPResponse[dtos.StudentLookupOut]:
    try:
        student = await service.lookup_student_by_phone(
            requester=identity,
            phone_number=payload.phone_number,
        )
    except Exception as error:
        _raise_http(error)
    return HTTPResponse(
        success=True,
        message="Student retrieved.",
        data=dtos.StudentLookupOut.model_validate(student, from_attributes=True),
    )
