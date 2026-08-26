import asyncio
import logging
import signal
from contextlib import suppress

from src.core.config import ENVS
from src.modules.identity.infra import PostgresNotificationRecipientDirectory
from src.shared.infra import SESSION_MAKER

from ..application import CampaignProcessor
from ..infra import ConsoleSmsSender, NotificationRepository

logger = logging.getLogger(__name__)


async def run_worker() -> None:
    settings = ENVS.NOTIFICATIONS
    processor = CampaignProcessor(
        repo=NotificationRepository(),
        recipient_directory=PostgresNotificationRecipientDirectory(),
        sms_sender=ConsoleSmsSender(),
        session_maker=SESSION_MAKER,
        batch_size=settings.BATCH_SIZE,
        lease_seconds=settings.LEASE_SECONDS,
        max_attempts=settings.MAX_ATTEMPTS,
        base_delay_seconds=settings.BASE_DELAY_SECONDS,
        max_delay_seconds=settings.MAX_DELAY_SECONDS,
    )
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(signum, stopping.set)

    logger.info("Notifications worker started")
    while not stopping.is_set():
        try:
            if await processor.process_one():
                continue
        except Exception:
            logger.exception("Notifications worker polling failed")
        try:
            await asyncio.wait_for(
                stopping.wait(), timeout=settings.POLL_INTERVAL_SECONDS
            )
        except TimeoutError:
            pass
    logger.info("Notifications worker stopped")


def main() -> None:
    logging.basicConfig(level=ENVS.FASTAPI.LOG_LEVEL)
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
