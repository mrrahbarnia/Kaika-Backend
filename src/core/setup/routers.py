from fastapi import APIRouter

from src.core.config import ENVS
from src.modules.identity_provider.entrypoint import v1_auth_router
from src.modules.study_room.entrypoint import v1_category_router, v1_room_router
from src.modules.todo.entrypoint import v1_todo_router

router = APIRouter(prefix=f"{ENVS.FASTAPI.ENDPOINT_PREFIX}")

router.include_router(router=v1_auth_router)
router.include_router(router=v1_room_router)
router.include_router(router=v1_todo_router)
router.include_router(router=v1_category_router)
