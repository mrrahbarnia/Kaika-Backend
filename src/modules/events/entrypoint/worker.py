import asyncio
import importlib
import logging
import os
import signal
import socket
from contextlib import suppress
from logging.config import dictConfig
from pathlib import Path

from uuid6 import uuid7

from src.core.config import ENVS
from src.shared.infra import REDIS_CLIENT, SESSION_MAKER

from ..application import DEFAULT_REGISTRY, EventConsumer, RetryPolicy
from ..infrastructure import PostgresEventRepo

logger = logging.getLogger(__name__)


def configure_logging() -> None:
    dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "json": {
                    "()": "pythonjsonlogger.json.JsonFormatter",
                    "format": (
                        "%(asctime)s %(name)s %(levelname)s %(funcName)s %(message)s"
                    ),
                }
            },
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "level": ENVS.FASTAPI.LOG_LEVEL,
                    "formatter": "json",
                }
            },
            "root": {
                "level": ENVS.FASTAPI.LOG_LEVEL,
                "handlers": ["console"],
            },
        }
    )


def discover_handler_modules(
    modules_root: Path | None = None,
) -> tuple[str, ...]:
    root = modules_root or Path(__file__).resolve().parents[2]
    discovered: list[str] = []
    for context_path in sorted(root.iterdir()):
        if not context_path.is_dir() or not (context_path / "__init__.py").is_file():
            continue
        handlers_path = context_path / "application" / "event_handlers"
        if not (
            handlers_path.with_suffix(".py").is_file()
            or (handlers_path / "__init__.py").is_file()
        ):
            continue
        discovered.append(f"src.modules.{context_path.name}.application.event_handlers")
    return tuple(discovered)


def load_handler_modules() -> tuple[str, ...]:
    module_names = discover_handler_modules()
    for module_name in module_names:
        importlib.import_module(module_name)
        logger.info(
            "Loaded event handler module", extra={"handler_module": module_name}
        )
    return module_names


def worker_id() -> str:
    configured = ENVS.EVENTS.WORKER_ID
    if configured:
        return configured
    return f"{socket.gethostname()}:{os.getpid()}:{uuid7()}"


async def run_worker() -> None:
    loaded_modules = load_handler_modules()
    identity = worker_id()
    consumer = EventConsumer(
        repo=PostgresEventRepo(),
        session_maker=SESSION_MAKER,
        redis_client=REDIS_CLIENT,
        registry=DEFAULT_REGISTRY,
        batch_size=ENVS.EVENTS.BATCH_SIZE,
        lease_seconds=ENVS.EVENTS.LEASE_SECONDS,
        retry_policy=RetryPolicy(
            max_attempts=ENVS.EVENTS.MAX_ATTEMPTS,
            base_delay_seconds=ENVS.EVENTS.BASE_DELAY_SECONDS,
            backoff_multiplier=ENVS.EVENTS.BACKOFF_MULTIPLIER,
            max_delay_seconds=ENVS.EVENTS.MAX_DELAY_SECONDS,
            jitter_ratio=ENVS.EVENTS.JITTER_RATIO,
        ),
    )
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(signum, stopping.set)

    try:
        logger.info(
            "Event worker started",
            extra={
                "worker_id": identity,
                "handler_modules": loaded_modules,
            },
        )
        while not stopping.is_set():
            try:
                result = await consumer.run_once()
                handled = (
                    result.prepared_events
                    + result.dead_lettered_events
                    + result.completed_deliveries
                    + result.retried_deliveries
                    + result.dead_lettered_deliveries
                )
                if handled:
                    logger.info(
                        "Event worker batch completed",
                        extra={"worker_id": identity, "result": result},
                    )
                    continue
            except Exception:
                logger.exception(
                    "Event worker polling failed", extra={"worker_id": identity}
                )

            try:
                await asyncio.wait_for(
                    stopping.wait(), timeout=ENVS.EVENTS.POLL_INTERVAL_SECONDS
                )
            except TimeoutError:
                pass

    finally:
        await REDIS_CLIENT.aclose()
        logger.info("Event worker stopped", extra={"worker_id": identity})


def main() -> None:
    configure_logging()
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
