import datetime as dt
import os
import time
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.exam_analysis.infra import PostgresScheduledExamScheduleLookup
from src.modules.identity.infra import PostgresActiveStudentProfileLookup
from src.modules.insight import application, domain
from src.modules.insight.application import models
from src.modules.insight.infra import (
    MultiKeyCircuitBreaker,
    PostgresInsightRepository,
    PydanticAINarrativeSynthesizer,
)
from src.modules.learning_directory import domain as directory_domain
from src.modules.learning_directory.infra import (
    CurriculumLookupService,
    PostgresCatalogItemLookup,
)
from src.modules.learning_directory.infra.db_models import CatalogItemModel

# Stable Catalog Identifiers for Evaluation Tests
CATALOG_CHEM_SUBJECT = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-111111111110")
)
CATALOG_CHEM_KINETICS = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-111111111111")
)

CATALOG_BIO_SUBJECT = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-222222222220")
)
CATALOG_BIO_DIGESTION = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-222222222222")
)

CATALOG_MATH_SUBJECT = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-333333333330")
)
CATALOG_MATH_TRIG = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-333333333333")
)

CATALOG_PHYS_SUBJECT = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-444444444440")
)
CATALOG_PHYS_DYNAMICS = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-444444444444")
)


def extract_api_key(provider: str = "openai") -> str:
    """Extracts a valid API key from environment variables or .env."""
    if ENVS.INSIGHT.LLM_API_KEY and ENVS.INSIGHT.LLM_API_KEY.strip():
        return ENVS.INSIGHT.LLM_API_KEY.strip()
    for k in ENVS.INSIGHT.LLM_API_KEYS:
        if "dummy" in k.lower():
            continue
        if ":" in k:
            return k.split(":", 1)[1].strip()
        return k.strip()
    env_key = os.environ.get("OPENAI_API_KEY")
    if env_key and env_key.strip():
        return env_key.strip()
    if provider.lower() in ("anthropic", "claude"):
        ant_token = os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get(
            "ANTHROPIC_API_KEY"
        )
        if ant_token and ant_token.strip():
            return ant_token.strip()
    if provider.lower() in ("gemini", "google"):
        gem_key = os.environ.get("GEMINI_API_KEY")
        if gem_key and gem_key.strip():
            return gem_key.strip()
    raise ValueError(
        "No LLM API key found for live synthesis evaluation tests! "
        "Please set INSIGHT__LLM_API_KEY in .env or set OPENAI_API_KEY in environment."
    )


def create_live_synthesizer() -> PydanticAINarrativeSynthesizer:
    """Instantiates the real PydanticAINarrativeSynthesizer configured for live inference."""
    provider = ENVS.INSIGHT.LLM_PROVIDER or "openai"
    model_name = ENVS.INSIGHT.LLM_MODEL or "openai/gpt-4o-mini"
    api_key = extract_api_key(provider=provider)
    base_url = (
        os.environ.get("OPENAI_BASE_URL") or ENVS.INSIGHT.LLM_BASE_URL or None
    )

    circuit_breaker = MultiKeyCircuitBreaker(
        api_keys=[api_key],
        default_provider=provider,
        default_model=model_name,
    )
    return PydanticAINarrativeSynthesizer(
        circuit_breaker=circuit_breaker,
        provider_models={provider: model_name},
        openai_base_url=base_url,
    )


class AuditingNarrativeSynthesizer:
    """
    Transparent decorator over the live synthesizer that intercepts and records
    both the exact request prompt payload sent to the LLM and the raw response payload.
    """

    def __init__(self, real_synthesizer: PydanticAINarrativeSynthesizer) -> None:
        self._real = real_synthesizer
        self.last_user_prompt: str = ""
        self.last_system_prompt: str = ""
        self.last_result: models.SynthesizedReportPayload | None = None
        self.last_elapsed_seconds: float = 0.0

    async def synthesize(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> models.SynthesizedReportPayload:
        self.last_system_prompt = system_prompt
        self.last_user_prompt = user_prompt
        start = time.monotonic()
        result = await self._real.synthesize(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
        self.last_elapsed_seconds = time.monotonic() - start
        self.last_result = result
        return result


async def seed_eval_catalog_items(session: AsyncSession) -> None:
    """Seeds curriculum subjects and child sections for Chemistry, Biology, Math, and Physics."""
    from typing import Any

    now = datetime.now(UTC)
    items_to_seed: list[dict[Any, Any]] = [
        # Chemistry
        {
            CatalogItemModel.id: CATALOG_CHEM_SUBJECT,
            CatalogItemModel.parent_id: None,
            CatalogItemModel.name: "شیمی",
            CatalogItemModel.item_type: directory_domain.CatalogItemType.SUBJECT,
            CatalogItemModel.is_active: True,
            CatalogItemModel.created_at: now,
            CatalogItemModel.updated_at: now,
            CatalogItemModel.deleted_at: None,
        },
        {
            CatalogItemModel.id: CATALOG_CHEM_KINETICS,
            CatalogItemModel.parent_id: CATALOG_CHEM_SUBJECT,
            CatalogItemModel.name: "سینتیک شیمیایی",
            CatalogItemModel.item_type: directory_domain.CatalogItemType.SECTION,
            CatalogItemModel.is_active: True,
            CatalogItemModel.created_at: now,
            CatalogItemModel.updated_at: now,
            CatalogItemModel.deleted_at: None,
        },
        # Biology
        {
            CatalogItemModel.id: CATALOG_BIO_SUBJECT,
            CatalogItemModel.parent_id: None,
            CatalogItemModel.name: "زیست‌شناسی",
            CatalogItemModel.item_type: directory_domain.CatalogItemType.SUBJECT,
            CatalogItemModel.is_active: True,
            CatalogItemModel.created_at: now,
            CatalogItemModel.updated_at: now,
            CatalogItemModel.deleted_at: None,
        },
        {
            CatalogItemModel.id: CATALOG_BIO_DIGESTION,
            CatalogItemModel.parent_id: CATALOG_BIO_SUBJECT,
            CatalogItemModel.name: "گوارش و جذب مواد",
            CatalogItemModel.item_type: directory_domain.CatalogItemType.SECTION,
            CatalogItemModel.is_active: True,
            CatalogItemModel.created_at: now,
            CatalogItemModel.updated_at: now,
            CatalogItemModel.deleted_at: None,
        },
        # Math
        {
            CatalogItemModel.id: CATALOG_MATH_SUBJECT,
            CatalogItemModel.parent_id: None,
            CatalogItemModel.name: "ریاضیات تجربی",
            CatalogItemModel.item_type: directory_domain.CatalogItemType.SUBJECT,
            CatalogItemModel.is_active: True,
            CatalogItemModel.created_at: now,
            CatalogItemModel.updated_at: now,
            CatalogItemModel.deleted_at: None,
        },
        {
            CatalogItemModel.id: CATALOG_MATH_TRIG,
            CatalogItemModel.parent_id: CATALOG_MATH_SUBJECT,
            CatalogItemModel.name: "مثلثات",
            CatalogItemModel.item_type: directory_domain.CatalogItemType.SECTION,
            CatalogItemModel.is_active: True,
            CatalogItemModel.created_at: now,
            CatalogItemModel.updated_at: now,
            CatalogItemModel.deleted_at: None,
        },
        # Physics
        {
            CatalogItemModel.id: CATALOG_PHYS_SUBJECT,
            CatalogItemModel.parent_id: None,
            CatalogItemModel.name: "فیزیک ۳ دوازدهم",
            CatalogItemModel.item_type: directory_domain.CatalogItemType.SUBJECT,
            CatalogItemModel.is_active: True,
            CatalogItemModel.created_at: now,
            CatalogItemModel.updated_at: now,
            CatalogItemModel.deleted_at: None,
        },
        {
            CatalogItemModel.id: CATALOG_PHYS_DYNAMICS,
            CatalogItemModel.parent_id: CATALOG_PHYS_SUBJECT,
            CatalogItemModel.name: "دینامیک و حرکت دایره‌ای",
            CatalogItemModel.item_type: directory_domain.CatalogItemType.SECTION,
            CatalogItemModel.is_active: True,
            CatalogItemModel.created_at: now,
            CatalogItemModel.updated_at: now,
            CatalogItemModel.deleted_at: None,
        },
    ]

    for item_values in items_to_seed:
        stmt = (
            insert(CatalogItemModel)
            .values(item_values)
            .on_conflict_do_nothing(index_elements=[CatalogItemModel.id])
        )
        await session.execute(stmt)


def make_eval_worker_service(
    session_maker: async_sessionmaker[AsyncSession],
    repo: PostgresInsightRepository,
    clock: dt.datetime,
    synthesizer: application.NarrativeSynthesizer,
) -> application.InsightWorkerService:
    """Builds the complete production InsightWorkerService with the auditing synthesizer."""
    return application.InsightWorkerService(
        repo=repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        counselor_lookup=PostgresCounselorAssignmentLookup(),
        synthesizer=synthesizer,
        student_lookup=PostgresActiveStudentProfileLookup(),
        catalog_lookup=PostgresCatalogItemLookup(),
        curriculum_lookup=CurriculumLookupService(),
        schedule_lookup=PostgresScheduledExamScheduleLookup(),
        clock=lambda: clock,
    )
