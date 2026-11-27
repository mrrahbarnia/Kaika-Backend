import asyncio
import logging
import signal
from contextlib import suppress

from apscheduler.schedulers.asyncio import (  # type: ignore[import-untyped]
    AsyncIOScheduler,
)

from src.core.config import ENVS
from src.modules.gamification.domain import STREAK_TIME_ZONE
from src.modules.gamification.entrypoint.scheduler import (
    register_gamification_jobs,
)
from src.modules.insight.entrypoint.scheduler import (
    build_insight_scheduler_service,
    register_insight_jobs,
)

logger = logging.getLogger(__name__)


async def run_unified_scheduler() -> None:
    scheduler = AsyncIOScheduler(timezone=STREAK_TIME_ZONE)

    # 1. Register Gamification maintenance jobs
    register_gamification_jobs(scheduler)

    # 2. Register Insight SLA auto-release job (period generation is admin-triggered via API)
    insight_service = build_insight_scheduler_service()
    register_insight_jobs(scheduler, insight_service)

    scheduler.start()
    logger.info("Unified scheduler started (gamification + insight)")

    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(signum, stopping.set)

    await stopping.wait()
    scheduler.shutdown(wait=True)
    logger.info("Unified scheduler stopped")


def main() -> None:
    logging.basicConfig(level=ENVS.FASTAPI.LOG_LEVEL)
    asyncio.run(run_unified_scheduler())


if __name__ == "__main__":
    main()
