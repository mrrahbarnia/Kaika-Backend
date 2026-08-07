from fastapi import APIRouter

# from src.modules.auth.entrypoint import auth_router_v1
from src.core.config import ENVS

router = APIRouter(prefix=f"{ENVS.FASTAPI.ENDPOINT_PREFIX}")

# router.include_router(router=auth_router_v1)
