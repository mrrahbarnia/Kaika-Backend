import asyncio
import logging
import signal
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import (  # type: ignore[import-untyped]
    AsyncIOScheduler,
)
from apscheduler.triggers.cron import CronTrigger  # type: ignore[import-untyped]
from apscheduler.triggers.interval import (  # type: ignore[import-untyped]
    IntervalTrigger,
)

from src.core.config import ENVS
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.shared.infra import SESSION_MAKER

from ..application import (
    AutoReleaseExpiredReportsCommand,
    GenerateBiweeklyReportsBatchCommand,
    InsightCommandService,
)
from ..domain import TEHRAN_TIMEZONE
from ..infra import PostgresInsightRepository, StubNarrativeSynthesizer

logger = logging.getLogger(__name__)


def build_insight_service() -> InsightCommandService:
    return InsightCommandService(
        repo=PostgresInsightRepository(),
        session_maker=SESSION_MAKER,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        synthesizer=StubNarrativeSynthesizer(),
        counselor_lookup=PostgresCounselorAssignmentLookup(),
    )


def register_insight_jobs(
    scheduler: AsyncIOScheduler, service: InsightCommandService
) -> None:
    async def run_biweekly_cycle() -> None:
        today = datetime.now(UTC).date()
        period_end = today
        period_start = today - timedelta(days=14)
        logger.info(
            "Starting bi-weekly insight generation job",
            extra={"start": str(period_start), "end": str(period_end)},
        )
        count = await service.generate_biweekly_reports(
            GenerateBiweeklyReportsBatchCommand(
                period_start_date=period_start,
                period_end_date=period_end,
                batch_size=50,
            )
        )
        logger.info("Completed bi-weekly insight generation", extra={"generated": count})

    async def run_sla_auto_release() -> None:
        count = await service.auto_release_expired_reports(
            AutoReleaseExpiredReportsCommand(sla_hours=48)
        )
        if count > 0:
            logger.info("Auto-released expired insight reports", extra={"count": count})

    scheduler.add_job(  # # type: ignore
        run_biweekly_cycle,
        CronTrigger(
            hour=2,
            minute=0,
            timezone=TEHRAN_TIMEZONE,
        ),
        id="insight-biweekly-cycle",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=86_400,
    )

    scheduler.add_job(  # # type: ignore
        run_sla_auto_release,
        IntervalTrigger(minutes=30),
        id="insight-sla-auto-release",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )


async def run_scheduler() -> None:
    service = build_insight_service()
    scheduler = AsyncIOScheduler(timezone=TEHRAN_TIMEZONE)
    register_insight_jobs(scheduler, service)
    scheduler.start()

    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stopping.set)
    logger.info("Insight standalone scheduler started")
    await stopping.wait()
    scheduler.shutdown(wait=True)


def main() -> None:
    logging.basicConfig(level=ENVS.FASTAPI.LOG_LEVEL)
    asyncio.run(run_scheduler())


if __name__ == "__main__":
    main()
