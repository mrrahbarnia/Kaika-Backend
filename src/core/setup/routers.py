from fastapi import APIRouter

from src.core.config import ENVS
from src.modules.counselor_relations.entrypoint import v1_counselor_relations_router

# from src.modules.course.entrypoint import v1_course_router
from src.modules.gamification.entrypoint import v1_gamification_router
from src.modules.identity.entrypoint import v1_auth_router, v1_user_router
from src.modules.learning_catalog.entrypoint import v1_learning_catalog_router
from src.modules.notifications.entrypoint import v1_notifications_router
from src.modules.ranking.entrypoint import v1_ranking_router
from src.modules.study.entrypoint import v1_study_router

router = APIRouter(prefix=f"{ENVS.FASTAPI.ENDPOINT_PREFIX}")

router.include_router(router=v1_auth_router)
router.include_router(router=v1_user_router)
router.include_router(router=v1_learning_catalog_router)
router.include_router(router=v1_notifications_router)
# router.include_router(router=v1_course_router)
router.include_router(router=v1_gamification_router)
router.include_router(router=v1_counselor_relations_router)
router.include_router(router=v1_ranking_router)
router.include_router(router=v1_study_router)
