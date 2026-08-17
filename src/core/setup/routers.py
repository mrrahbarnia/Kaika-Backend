from fastapi import APIRouter

from src.core.config import ENVS
from src.modules.gamification.entrypoint import v1_gamification_router
from src.modules.identity.entrypoint import v1_auth_router

router = APIRouter(prefix=f"{ENVS.FASTAPI.ENDPOINT_PREFIX}")

router.include_router(router=v1_auth_router)
router.include_router(router=v1_gamification_router)
