import logging
import traceback
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity_provider.types import AccessTokenPayload
from src.shared.const import DomainError
from src.shared.entrypoint import (
    AppBaseException,
    BadRequestException,
    HTTPResponse,
    ServerError,
    handle_service_errors,
)
from src.shared.entrypoint.dependencies import get_session_maker, get_token_payload

from ....application import services
from ....domain import RoomID
from ....infra import CategoryRepo, RoomRepo
from . import dependencies as dc
from . import dtos

logger = logging.getLogger(__name__)

category_router = APIRouter(prefix="/category", tags=["category"])
room_router = APIRouter(prefix="/rooms", tags=["rooms"])


@category_router.post("", status_code=status.HTTP_201_CREATED)
async def create_category(
    payload: dtos.CreateCategoryIn,
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[CategoryRepo, Depends(dc.get_category_repo)],
    token_payload: Annotated[AccessTokenPayload, Depends(get_token_payload)],
) -> HTTPResponse[dtos.CreateCategoryOut]:
    try:
        service_result = await services.CategoryService(
            repo=repo, session_maker=session_maker
        ).create(
            requested_user_role=token_payload["role"],
            req=services.CreateCategoryRequest(
                name=payload.name, description=payload.name, parent_id=payload.parent_id
            ),
        )
        res = handle_service_errors(service_result)

        return HTTPResponse[dtos.CreateCategoryOut](
            success=True,
            message="Category created successfully.",
            data=dtos.CreateCategoryOut(
                id=res.id, name=payload.name, parent_id=payload.parent_id
            ),
        )

    except AppBaseException:
        raise

    except DomainError as ex:
        raise BadRequestException(data=ex.message)

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))


@room_router.post("", status_code=status.HTTP_201_CREATED)
async def create_room(
    payload: dtos.CreateRoomIn,
    token_payload: Annotated[AccessTokenPayload, Depends(get_token_payload)],
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    room_repo: Annotated[RoomRepo, Depends(dc.get_room_repo)],
    category_repo: Annotated[CategoryRepo, Depends(dc.get_category_repo)],
) -> HTTPResponse[dtos.CreateRoomOut]:
    try:
        service_result = await services.StudyRoomService(
            room_repo=room_repo,
            category_repo=category_repo,
            session_maker=session_maker,
        ).create_room(
            requested_user_id=token_payload["user_id"],
            req=services.CreateRoomRequest(
                name=payload.name,
                description=payload.description,
                privacy=payload.privacy,
                category_ids=payload.category_ids,
            ),
        )

        res = handle_service_errors(service_result)

        return HTTPResponse[dtos.CreateRoomOut](
            success=True,
            message="Room created successfully.",
            data=dtos.CreateRoomOut(
                room_id=res.room_id,
                invite_code=res.invite_code.value,
            ),
        )

    except AppBaseException:
        raise

    except DomainError as ex:
        raise BadRequestException(data=ex.message)

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))


@room_router.post("/{room_id}/enter", status_code=status.HTTP_200_OK)
async def enter_room(
    room_id: RoomID,
    token_payload: Annotated[AccessTokenPayload, Depends(get_token_payload)],
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    room_repo: Annotated[RoomRepo, Depends(dc.get_room_repo)],
    category_repo: Annotated[CategoryRepo, Depends(dc.get_category_repo)],
) -> HTTPResponse[dtos.EnterRoomOut]:
    try:
        service_result = await services.StudyRoomService(
            room_repo=room_repo,
            category_repo=category_repo,
            session_maker=session_maker,
        ).enter_room(
            requested_user_id=token_payload["user_id"],
            req=services.EnterRoomRequest(
                room_id=RoomID(room_id),
            ),
        )

        res = handle_service_errors(service_result)

        return HTTPResponse[dtos.EnterRoomOut](
            success=True,
            message="Room entered successfully.",
            data=dtos.EnterRoomOut(
                room_id=res.room_id,
                user_id=res.user_id,
                role=res.role,
                status=res.status,
            ),
        )

    except AppBaseException:
        raise

    except DomainError as ex:
        raise BadRequestException(data=ex.message)

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))
