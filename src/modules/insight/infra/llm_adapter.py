import logging
import time
from datetime import UTC, datetime

import httpx2
from pydantic_ai import Agent, ModelSettings
from pydantic_ai.models import Model, create_async_httpx2_client
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider

from ..application import models
from .circuit_breaker import LLMKeyConfig, MultiKeyCircuitBreaker

logger = logging.getLogger(__name__)


class PydanticAINarrativeSynthesizer:
    """
    LLM narrative synthesizer utilizing PydanticAI's unified Agent abstraction,
    equipped with multi-key circuit breaker, dynamic multi-provider model selection,
    and connection pooling.
    """

    def __init__(
        self,
        circuit_breaker: MultiKeyCircuitBreaker,
        provider_models: dict[str, str] | None = None,
        http_client: httpx2.AsyncClient | None = None,
        openai_base_url: str | None = None,
    ) -> None:
        self._circuit_breaker = circuit_breaker
        self._provider_models: dict[str, str] = dict(provider_models or {})
        self._openai_base_url = openai_base_url
        self._http_client = (
            http_client
            if http_client is not None
            else create_async_httpx2_client(timeout=45.0)
        )
        self._agent: Agent[None, models.SynthesizedReportPayload] = Agent(
            output_type=models.SynthesizedReportPayload,
            model_settings=ModelSettings(temperature=0.6),
        )

    def _create_model(self, config: LLMKeyConfig) -> Model:
        provider = config.provider.lower()
        model_name = config.model_name or self._provider_models.get(provider)
        if not model_name:
            raise ValueError(
                f"No LLM model configured for provider '{provider}'. "
                "Specify model in key tag or configure in environment."
            )

        if provider in ("gemini", "google"):
            return GoogleModel(
                model_name,
                provider=GoogleProvider(
                    api_key=config.api_key,
                    http_client=self._http_client,
                ),
            )
        if provider in ("anthropic", "claude"):
            return AnthropicModel(
                model_name,
                provider=AnthropicProvider(
                    api_key=config.api_key,
                    http_client=self._http_client,
                ),
            )
        return OpenAIChatModel(
            model_name,
            provider=OpenAIProvider(
                base_url=self._openai_base_url,
                api_key=config.api_key,
                http_client=self._http_client,
            ),
        )

    async def synthesize(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> models.SynthesizedReportPayload:
        now = datetime.now(UTC)
        active_config = self._circuit_breaker.get_active_key_config(now)
        logger.info(
            "Synthesizing narrative with LLM provider via PydanticAI",
            extra={
                "provider": active_config.provider,
                "model": active_config.model_name,
            },
        )
        start_time = time.monotonic()
        model = self._create_model(active_config)
        try:
            run_result = await self._agent.run(
                user_prompt,
                model=model,
                instructions=system_prompt.strip(),
            )

            elapsed_latency = time.monotonic() - start_time
            self._circuit_breaker.record_success(
                active_config.api_key, latency_seconds=elapsed_latency, now=now
            )
            return run_result.output

        except Exception as exc:
            self._circuit_breaker.record_failure(active_config.api_key, exc, now)
            raise
