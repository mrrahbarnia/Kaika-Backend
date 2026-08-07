import logging
import traceback
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.entrypoint import (
    AppBaseException,
    HTTPResponse,
    ServerError,
    handle_service_errors,
)
from src.shared.entrypoint.dependencies import get_session_maker

from ....application import AuthService, RegisterRequest, UserService
from ....infra import UserRepo
from . import dependencies as dc
from . import dtos

logger = logging.getLogger(__name__)

auth_router = APIRouter(prefix="/auth")
user_router = APIRouter(prefix="/users")


@auth_router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    payload: dtos.RegisterIn,
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[UserRepo, Depends(dc.get_repo)],
    auth_service: Annotated[AuthService, Depends(dc.get_auth_service)],
) -> HTTPResponse[dtos.RegisterOut]:
    try:
        service_result = await UserService(
            auth_service=auth_service, repo=repo, session_maker=session_maker
        ).register(
            req=RegisterRequest(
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
