import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.identity_provider.domain import UserID

from ..domain import TodoID
from .db_models import Todo


class TodoRepo:
    async def add(
        self,
        session: AsyncSession,
        user_id: UserID,
        title: str,
        description: str | None,
    ) -> TodoID | None:
        stmt = (
            sa.insert(Todo)
            .values(
                {
                    Todo.user_id: user_id,
                    Todo.title: title,
                    Todo.description: description,
                }
            )
            .returning(Todo.id)
        )
        todo_id = await session.scalar(stmt)
        return todo_id

    async def list_by_user(self, session: AsyncSession, user_id: UserID) -> list[Todo]:
        stmt = (
            sa.select(Todo)
            .where(Todo.user_id == user_id)
            .order_by(Todo.created_at.desc())
        )
        return list((await session.scalars(stmt)).all())

    async def mark_as_done(
        self, session: AsyncSession, todo_id: TodoID, user_id: UserID
    ) -> TodoID | None:
        stmt = (
            sa.update(Todo)
            .where(sa.and_(Todo.id == todo_id, Todo.user_id == user_id))
            .values({Todo.is_done: True})
            .returning(Todo.id)
        )
        updated_todo = await session.scalar(stmt)
        return updated_todo

    async def delete(
        self, session: AsyncSession, todo_id: TodoID, user_id: UserID
    ) -> TodoID | None:
        stmt = (
            sa.delete(Todo)
            .where(sa.and_(Todo.id == todo_id, Todo.user_id == user_id))
            .returning(Todo.id)
        )
        deleted_todo = await session.scalar(stmt)
        return deleted_todo
