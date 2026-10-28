import asyncio
import logging
import signal
from contextlib import suppress

from apscheduler.schedulers.asyncio import (  # type: ignore[import-untyped]
    AsyncIOScheduler,
)
from apscheduler.triggers.cron import CronTrigger  # type: ignore[import-untyped]

from src.core.config import ENVS
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.shared.infra import SESSION_MAKER

from ..application import GamificationService
from ..domain import STREAK_TIME_ZONE
from ..infra import PostgresGamificationRepository

logger = logging.getLogger(__name__)


def build_service() -> GamificationService:
    settings = ENVS.GAMIFICATION
    return GamificationService(
        repo=PostgresGamificationRepository(),
        session_maker=SESSION_MAKER,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        max_frozen_days=settings.MAX_FROZEN_DAYS,
        daily_study_minutes=settings.DAILY_STUDY_MINUTES,
        xp_half_units_per_minute=settings.xp_half_units_per_minute,
        max_xp_session_minutes=settings.MAX_XP_SESSION_MINUTES,
        exam_analysis_xp=settings.EXAM_ANALYSIS_XP,
        # [v2] rest_max_days=settings.REST_MAX_DAYS,
        # [v2] rest_lead_hours=settings.REST_LEAD_HOURS,
        # [v2] rest_cooldown_days=settings.REST_COOLDOWN_DAYS,
        finalization_grace_minutes=settings.FINALIZATION_GRACE_MINUTES,
    )


def register_gamification_jobs(
    scheduler: AsyncIOScheduler, service: GamificationService | None = None
) -> None:
    svc = service or build_service()

    async def run_maintenance() -> None:
        processed = await svc.run_maintenance(
            batch_size=ENVS.GAMIFICATION.MAINTENANCE_BATCH_SIZE
        )
        logger.info("Gamification maintenance completed", extra={"profiles": processed})

    scheduler.add_job(  # # type: ignore
        run_maintenance,
        CronTrigger(
            hour=0,
            minute=ENVS.GAMIFICATION.SCHEDULER_MINUTE,
            timezone=STREAK_TIME_ZONE,
        ),
        id="gamification-maintenance",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=86_400,
    )


async def run_scheduler() -> None:
    service = build_service()
    scheduler = AsyncIOScheduler(timezone=STREAK_TIME_ZONE)
    register_gamification_jobs(scheduler, service)
    scheduler.start()
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(signum, stopping.set)
    logger.info("Gamification scheduler started")
    await stopping.wait()
    scheduler.shutdown(wait=True)


def main() -> None:
    logging.basicConfig(level=ENVS.FASTAPI.LOG_LEVEL)
    asyncio.run(run_scheduler())


if __name__ == "__main__":
    main()
