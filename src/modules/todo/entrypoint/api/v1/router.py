import logging
import traceback
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity_provider.types import AccessTokenPayload
from src.shared.entrypoint import (
    AppBaseException,
    HTTPResponse,
    ServerError,
    handle_service_errors,
)
from src.shared.entrypoint.dependencies import get_session_maker, get_token_payload

from ....application import services
from ....domain import TodoID
from ....infra import TodoRepo
from . import dependencies as dc
from . import dtos

logger = logging.getLogger(__name__)

todo_router = APIRouter(prefix="/todos", tags=["todos"])


@todo_router.post("", status_code=status.HTTP_201_CREATED)
async def create_todo(
    payload: dtos.CreateTodoIn,
    token_payload: Annotated[AccessTokenPayload, Depends(get_token_payload)],
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[TodoRepo, Depends(dc.get_repo)],
) -> HTTPResponse[dtos.CreateTodoOut]:
    try:
        service_result = await services.TodoService(
            repo=repo, session_maker=session_maker
        ).create(
            requested_user_id=token_payload["user_id"],
            req=services.CreateTodoRequest(
                title=payload.title,
                description=payload.description,
            ),
        )
        res = handle_service_errors(service_result)

        return HTTPResponse[dtos.CreateTodoOut](
            success=True,
            message="Todo created successfully.",
            data=dtos.CreateTodoOut(todo_id=res.todo_id),
        )

    except AppBaseException:
        raise

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))


@todo_router.get("", status_code=status.HTTP_200_OK)
async def list_todos(
    token_payload: Annotated[AccessTokenPayload, Depends(get_token_payload)],
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[TodoRepo, Depends(dc.get_repo)],
) -> HTTPResponse[dtos.ListTodosOut]:
    try:
        res = await services.TodoService(repo=repo, session_maker=session_maker).list(
            requested_user_id=token_payload["user_id"]
        )

        return HTTPResponse[dtos.ListTodosOut](
            success=True,
            message="Todos fetched successfully.",
            data=dtos.ListTodosOut(
                todos=[
                    dtos.TodoOut(
                        id=todo.id,
                        title=todo.title,
                        description=todo.description,
                        is_done=todo.is_done,
                        created_at=todo.created_at,
                        updated_at=todo.updated_at,
                    )
                    for todo in res.todos
                ]
            ),
        )

    except AppBaseException:
        raise

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))


@todo_router.patch("/{todo_id}/done", status_code=status.HTTP_200_OK)
async def mark_todo_as_done(
    todo_id: TodoID,
    token_payload: Annotated[AccessTokenPayload, Depends(get_token_payload)],
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[TodoRepo, Depends(dc.get_repo)],
) -> HTTPResponse[None]:
    try:
        service_result = await services.TodoService(
            repo=repo, session_maker=session_maker
        ).mark_as_done(
            requested_user_id=token_payload["user_id"],
            req=services.MarkTodoDoneRequest(todo_id=todo_id),
        )
        handle_service_errors(service_result)

        return HTTPResponse[None](
            success=True,
            message="Todo marked as done successfully.",
            data=None,
        )

    except AppBaseException:
        raise

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))


@todo_router.delete("/{todo_id}", status_code=status.HTTP_200_OK)
async def delete_todo(
    todo_id: TodoID,
    token_payload: Annotated[AccessTokenPayload, Depends(get_token_payload)],
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[TodoRepo, Depends(dc.get_repo)],
) -> HTTPResponse[None]:
    try:
        service_result = await services.TodoService(
            repo=repo, session_maker=session_maker
        ).delete(
            requested_user_id=token_payload["user_id"],
            req=services.DeleteTodoRequest(todo_id=todo_id),
        )
        handle_service_errors(service_result)

        return HTTPResponse[None](
            success=True,
            message="Todo deleted successfully.",
            data=None,
        )

    except AppBaseException:
        raise

    except Exception as ex:
        logger.error(traceback.format_exc())
        raise ServerError(data=str(ex))
