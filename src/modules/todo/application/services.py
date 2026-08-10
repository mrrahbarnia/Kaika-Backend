from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity_provider.domain import UserID
from src.shared.service import Error

from ..domain import TodoID
from ..infra import TodoRepo


@dataclass(frozen=True)
class CreateTodoRequest:
    title: str
    description: str | None = None


@dataclass(frozen=True)
class CreateTodoResponse:
    todo_id: TodoID


@dataclass(frozen=True)
class TodoItem:
    id: TodoID
    title: str
    description: str | None
    is_done: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ListTodosResponse:
    todos: list[TodoItem]


@dataclass(frozen=True)
class MarkTodoDoneRequest:
    todo_id: TodoID


@dataclass(frozen=True)
class DeleteTodoRequest:
    todo_id: TodoID


class TodoService:
    def __init__(
        self, repo: TodoRepo, session_maker: async_sessionmaker[AsyncSession]
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def create(
        self, requested_user_id: UserID, req: CreateTodoRequest
    ) -> CreateTodoResponse | Error:
        async with self._session_maker.begin() as session:
            todo_id = await self._repo.add(
                session=session,
                user_id=requested_user_id,
                title=req.title,
                description=req.description,
            )
            if todo_id is None:
                return Error.internal_error(details="Database internal error")

        return CreateTodoResponse(todo_id=todo_id)

    async def list(self, requested_user_id: UserID) -> ListTodosResponse:
        async with self._session_maker.begin() as session:
            todos = await self._repo.list_by_user(
                session=session, user_id=requested_user_id
            )

        return ListTodosResponse(
            todos=[
                TodoItem(
                    id=todo.id,
                    title=todo.title,
                    description=todo.description,
                    is_done=todo.is_done,
                    created_at=todo.created_at,
                    updated_at=todo.updated_at,
                )
                for todo in todos
            ]
        )

    async def mark_as_done(
        self, requested_user_id: UserID, req: MarkTodoDoneRequest
    ) -> None | Error:
        async with self._session_maker.begin() as session:
            todo_id = await self._repo.mark_as_done(
                session=session, todo_id=req.todo_id, user_id=requested_user_id
            )
            if todo_id is None:
                return Error.not_found(
                    entity="todo", field_name="id", field_value=req.todo_id
                )

        return None

    async def delete(
        self, requested_user_id: UserID, req: DeleteTodoRequest
    ) -> None | Error:
        async with self._session_maker.begin() as session:
            todo_id = await self._repo.delete(
                session=session, todo_id=req.todo_id, user_id=requested_user_id
            )
            if todo_id is None:
                return Error.not_found(
                    entity="todo", field_name="id", field_value=req.todo_id
                )

        return None
