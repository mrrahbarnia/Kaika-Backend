from fastapi import APIRouter

from src.core.config import ENVS

# from src.modules.course.entrypoint import v1_course_router
from src.modules.gamification.entrypoint import v1_gamification_router
from src.modules.identity.entrypoint import v1_auth_router, v1_user_router
from src.modules.ranking.entrypoint import v1_ranking_router
from src.modules.study.entrypoint import v1_study_router
from src.modules.taxonomy.entrypoint import v1_taxonomy_router

router = APIRouter(prefix=f"{ENVS.FASTAPI.ENDPOINT_PREFIX}")

router.include_router(router=v1_auth_router)
router.include_router(router=v1_user_router)
# router.include_router(router=v1_course_router)
router.include_router(router=v1_gamification_router)
router.include_router(router=v1_ranking_router)
router.include_router(router=v1_taxonomy_router)
router.include_router(router=v1_study_router)
