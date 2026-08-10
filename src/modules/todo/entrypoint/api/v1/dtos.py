from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from src.shared.utils import StrippedStr

from ....domain import TodoID


class CreateTodoIn(BaseModel):
    title: Annotated[StrippedStr, Field(max_length=255)]
    description: StrippedStr | None = None


class CreateTodoOut(BaseModel):
    todo_id: TodoID


class TodoOut(BaseModel):
    id: TodoID
    title: str
    description: str | None
    is_done: bool
    created_at: datetime
    updated_at: datetime


class ListTodosOut(BaseModel):
    todos: list[TodoOut]
