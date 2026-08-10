import logging
import traceback
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.shared.entrypoint import (
    AppBaseException,
    HTTPResponse,
    ServerError,
    handle_service_errors,
)
from src.shared.entrypoint.dependencies import (
    get_session_maker,
    get_token_payload,
)

from ....application import services
from ....infra import JWT, PasswordEncryptor, UserRepo
from ....types import AccessTokenPayload, RefreshTokenPayload
from . import dependencies as dc
from . import dtos

logger = logging.getLogger(__name__)

auth_router = APIRouter(prefix="/auth", tags=["auth"])
user_router = APIRouter(prefix="/users", tags=["users"])


@auth_router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    payload: dtos.RegisterIn,
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    jwt_service: Annotated[JWT, Depends(dc.get_jwt_service)],
    password_encryptor: Annotated[
        PasswordEncryptor, Depends(dc.get_password_encryptor)
    ],
    repo: Annotated[UserRepo, Depends(dc.get_repo)],
) -> HTTPResponse[dtos.RegisterOut]:
    try:
        service_result = await services.AuthService(
            repo=repo,
            session_maker=session_maker,
            jwt=jwt_service,
            password_encryptor=password_encryptor,
        ).register(
            req=services.RegisterRequest(
                first_name=payload.first_name,
                last_name=payload.last_name,
                phone_number=payload.phone_number,
                password=payload.password,
            )
        )

        res = handle_service_errors(service_result)

        return HTTPResponse[dtos.RegisterOut](
            success=True,
            message="Registered successfully.",
            data=dtos.RegisterOut(user_id=res.user_id),
        )

    except AppBaseException:
        raise

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))


@auth_router.post("/login", status_code=status.HTTP_200_OK)
async def login(
    payload: dtos.LoginIn,
    response: Response,
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    jwt_service: Annotated[JWT, Depends(dc.get_jwt_service)],
    password_encryptor: Annotated[
        PasswordEncryptor, Depends(dc.get_password_encryptor)
    ],
    repo: Annotated[UserRepo, Depends(dc.get_repo)],
) -> HTTPResponse[dtos.LoginOut]:
    try:
        service_result = await services.AuthService(
            repo=repo,
            session_maker=session_maker,
            jwt=jwt_service,
            password_encryptor=password_encryptor,
        ).login(
            services.LoginRequest(
                phone_number=payload.phone_number,
                password=payload.password,
            )
        )

        res = handle_service_errors(service_result)

        response.set_cookie(
            key="refresh_token",
            value=res.refresh_token,
            httponly=True,
            secure=ENVS.JWT.REFRESH_TOKEN_SECURE,
            samesite=ENVS.JWT.REFRESH_TOKEN_SAME_SITE,
            max_age=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY * 24 * 60 * 60,
            path="/",
        )

        return HTTPResponse[dtos.LoginOut](
            success=True,
            message="Logged in successfully.",
            data=dtos.LoginOut(
                access_token=res.access_token,
            ),
        )

    except AppBaseException:
        raise

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))


@auth_router.post("/refresh", status_code=status.HTTP_200_OK)
async def refresh_tokens(
    response: Response,
    refresh_token_payload: Annotated[
        RefreshTokenPayload, Depends(dc.get_refresh_token_payload)
    ],
    jwt_service: Annotated[JWT, Depends(dc.get_jwt_service)],
) -> HTTPResponse[dtos.RefreshOut]:
    try:
        # TODO - Later check the service for user role and put role into access_token

        access_token = jwt_service.create_access_token(
            token_payload={
                "user_id": refresh_token_payload["user_id"],
                "role": refresh_token_payload["role"],
            },
            access_token_expires_minute=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        )
        refresh_token = jwt_service.create_refresh_token(
            token_payload={
                "user_id": refresh_token_payload["user_id"],
                "role": refresh_token_payload["role"],
            },
            refresh_token_expires_day=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
        )

        response.set_cookie(
            key="refresh_token",
            value=refresh_token,
            httponly=True,
            secure=ENVS.JWT.REFRESH_TOKEN_SECURE,
            samesite=ENVS.JWT.REFRESH_TOKEN_SAME_SITE,
            max_age=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY * 24 * 60 * 60,
            path="/",
        )

        return HTTPResponse[dtos.RefreshOut](
            success=True,
            message="Tokens refreshed successfully.",
            data=dtos.RefreshOut(
                access_token=access_token,
            ),
        )

    except AppBaseException:
        raise

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))


@auth_router.post("/logout", status_code=status.HTTP_200_OK)
async def logout(
    response: Response, _: Annotated[AccessTokenPayload, Depends(get_token_payload)]
) -> HTTPResponse[None]:
    try:
        response.delete_cookie(
            key="refresh_token",
            path="/",
            httponly=True,
            secure=ENVS.JWT.REFRESH_TOKEN_SECURE,
            samesite=ENVS.JWT.REFRESH_TOKEN_SAME_SITE,
        )
        return HTTPResponse[None](
            success=True,
            message="Logged out successfully.",
            data=None,
        )

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))
