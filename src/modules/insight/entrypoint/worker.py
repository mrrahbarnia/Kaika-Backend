import asyncio
import logging
import signal
from contextlib import suppress

from src.core.config import ENVS
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity.infra import PostgresActiveStudentProfileLookup
from src.modules.learning_directory.infra import (
    PostgresCatalogItemLookup,
    PostgresCurriculumLookup,
)
from src.shared.infra import SESSION_MAKER

from ..application import InsightWorkerService
from ..infra import (
    MultiKeyCircuitBreaker,
    PostgresInsightRepository,
    PydanticAINarrativeSynthesizer,
)

logger = logging.getLogger(__name__)


def build_insight_worker_service(
    api_keys: list[str] | None = None,
) -> InsightWorkerService:
    settings = ENVS.INSIGHT
    keys: list[str] = api_keys if api_keys is not None else list(settings.LLM_API_KEYS)

    circuit_breaker = MultiKeyCircuitBreaker(
        api_keys=keys,
        default_provider=settings.DEFAULT_LLM_PROVIDER,
        default_model=settings.DEFAULT_LLM_MODEL,
        failure_threshold=3,
        cooldown_seconds=300.0,
        max_acceptable_latency_seconds=20.0,
        slow_threshold=2,
    )
    provider_models: dict[str, str] = {
        "openai": settings.OPENAI_MODEL,
        "gemini": settings.GEMINI_MODEL,
        "google": settings.GEMINI_MODEL,
        "anthropic": settings.ANTHROPIC_MODEL,
        "claude": settings.ANTHROPIC_MODEL,
    }
    synthesizer = PydanticAINarrativeSynthesizer(
        circuit_breaker=circuit_breaker,
        provider_models=provider_models,
    )
    counselor_lookup = PostgresCounselorAssignmentLookup()
    outbox_writer = OutboxWriter(PostgresEventRepo())
    return InsightWorkerService(
        repo=PostgresInsightRepository(),
        session_maker=SESSION_MAKER,
        outbox_writer=outbox_writer,
        counselor_lookup=counselor_lookup,
        synthesizer=synthesizer,
        student_lookup=PostgresActiveStudentProfileLookup(),
        catalog_lookup=PostgresCatalogItemLookup(),
        curriculum_lookup=PostgresCurriculumLookup(),
    )


async def run_worker() -> None:
    settings = ENVS.INSIGHT
    service = build_insight_worker_service()
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(signum, stopping.set)

    logger.info("Insight narrative synthesis worker started")
    while not stopping.is_set():
        try:
            processed = await service.process_synthesis_batch(
                batch_size=settings.BATCH_SIZE,
                lease_seconds=settings.LEASE_SECONDS,
                max_concurrency=settings.MAX_CONCURRENCY,
            )
            if processed > 0:
                logger.info(
                    "Processed insight narrative synthesis batch",
                    extra={"completed_count": processed},
                )
                continue

        except Exception:
            logger.exception(
                "Synthesis worker polling cycle encountered an unexpected error"
            )

        try:
            await asyncio.wait_for(
                stopping.wait(), timeout=settings.POLL_INTERVAL_SECONDS
            )
        except TimeoutError:
            pass

    logger.info("Insight narrative synthesis worker stopped")


def main() -> None:
    logging.basicConfig(level=ENVS.FASTAPI.LOG_LEVEL)
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
