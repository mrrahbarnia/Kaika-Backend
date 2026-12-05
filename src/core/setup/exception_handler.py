from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from src.modules.identity.infra.jwt import (
    InvalidAccessToken,
    InvalidRefreshToken,
)
from src.shared.entrypoint import AppBaseException


async def invalid_access_tokens_exception_handler(
    request: Request,
    exc: InvalidAccessToken,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={
            "success": False,
            "message": "Invalid access token.",
            "data": {"reason": exc.__class__.__name__},
        },
    )


async def invalid_refresh_tokens_exception_handler(
    request: Request,
    exc: InvalidRefreshToken,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={
            "success": False,
            "message": "Invalid refresh token.",
            "data": {"reason": exc.__class__.__name__},
        },
    )


async def app_base_exception_handler(
    request: Request, exc: AppBaseException
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": exc.success,
            "message": exc.message,
            "data": exc.data,
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(
        AppBaseException,
        app_base_exception_handler,  # ty: ignore[invalid-argument-type]
    )

    app.add_exception_handler(
        InvalidAccessToken,
        invalid_access_tokens_exception_handler,  # ty: ignore[invalid-argument-type]
    )
    app.add_exception_handler(
        InvalidRefreshToken,
        invalid_refresh_tokens_exception_handler,  # ty: ignore[invalid-argument-type]
    )
