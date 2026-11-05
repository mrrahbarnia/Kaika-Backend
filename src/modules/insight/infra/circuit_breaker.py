import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum, auto

from src.shared.const import MessageError

logger = logging.getLogger(__name__)


class CircuitBreakerError(MessageError):
    default_message = "circuit breaker error"


class CircuitBreakerExhaustedError(CircuitBreakerError):
    default_message = "all LLM API keys are currently tripped or cooling down"


class CircuitBreakerState(StrEnum):
    CLOSED = auto()
    OPEN = auto()
    HALF_OPEN = auto()


@dataclass(frozen=True)
class LLMKeyConfig:
    provider: str
    api_key: str
    model_name: str | None = None


class KeyCircuitState:
    def __init__(
        self,
        api_key: str,
        *,
        name: str | None = None,
        default_provider: str = "openai",
        default_model: str = "gpt-4o-mini",
    ) -> None:
        self.raw_entry = api_key
        provider = default_provider
        model_name: str | None = default_model
        clean_key = api_key

        if ":" in api_key:
            tag, clean_key = api_key.split(":", 1)
            if "@" in tag:
                provider_part, model_part = tag.split("@", 1)
                provider = provider_part.strip().lower()
                model_name = model_part.strip()
            elif "/" in tag:
                provider_part, model_part = tag.split("/", 1)
                provider = provider_part.strip().lower()
                model_name = model_part.strip()
            else:
                provider = tag.strip().lower()
                model_name = default_model if provider == default_provider else None

        self.api_key = clean_key
        self.provider = provider
        self.model_name = model_name
        self.config = LLMKeyConfig(
            provider=self.provider,
            api_key=self.api_key,
            model_name=self.model_name,
        )
        self.state = CircuitBreakerState.CLOSED
        self.consecutive_failures = 0
        self.consecutive_slow_requests = 0
        self.last_latency_seconds = 0.0
        self.tripped_at: datetime | None = None
        self.trial_in_progress = False
        self.name = name if name is not None else f"{self.provider}:{self.masked_key}"

    @property
    def masked_key(self) -> str:
        if len(self.api_key) <= 8:
            return "***"

        return f"{self.api_key[:4]}...{self.api_key[-4:]}"


class MultiKeyCircuitBreaker:
    def __init__(
        self,
        api_keys: dict[str, str] | list[str],
        *,
        default_provider: str = "openai",
        default_model: str = "gpt-4o-mini",
        failure_threshold: int = 3,
        cooldown_seconds: float = 300.0,
        max_acceptable_latency_seconds: float = 20.0,
        slow_threshold: int = 2,
    ) -> None:
        if not api_keys:
            raise ValueError("at least one API key must be provided")

        if isinstance(api_keys, dict):
            self._keys = [
                KeyCircuitState(
                    api_key=key,
                    name=name,
                    default_provider=default_provider,
                    default_model=default_model,
                )
                for name, key in api_keys.items()
            ]
        else:
            self._keys = [
                KeyCircuitState(
                    api_key=k,
                    name=f"key_{i + 1}",
                    default_provider=default_provider,
                    default_model=default_model,
                )
                for i, k in enumerate(api_keys)
            ]
        self._default_provider = default_provider
        self._default_model = default_model
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._max_acceptable_latency_seconds = max_acceptable_latency_seconds
        self._slow_threshold = slow_threshold
        self._rr_index = 0

    @property
    def keys(self) -> list[KeyCircuitState]:
        return self._keys

    def _select_active_key_state(self, now: datetime) -> KeyCircuitState:
        # Check expired cooldowns and update OPEN -> HALF_OPEN
        for key_state in self._keys:
            if (
                key_state.state is CircuitBreakerState.OPEN
                and key_state.tripped_at is not None
            ):
                elapsed = (now - key_state.tripped_at).total_seconds()
                if elapsed >= self._cooldown_seconds:
                    key_state.state = CircuitBreakerState.HALF_OPEN
                    key_state.trial_in_progress = False
                    key_state.consecutive_slow_requests = 0
                    logger.warning(
                        "Circuit breaker key cooldown elapsed; entering HALF_OPEN trial probe",
                        extra={
                            "key_name": key_state.name,
                            "cooldown_seconds": self._cooldown_seconds,
                        },
                    )

        # Look for available CLOSED or available HALF_OPEN trial
        available: list[KeyCircuitState] = []
        for k in self._keys:
            if k.state is CircuitBreakerState.CLOSED or (
                k.state is CircuitBreakerState.HALF_OPEN and not k.trial_in_progress
            ):
                available.append(k)

        if not available:
            logger.error(
                "Circuit breaker exhausted: All LLM API keys are tripped (OPEN)",
                extra={"total_keys": len(self._keys)},
            )
            raise CircuitBreakerExhaustedError()

        # Round-robin selection among available keys
        self._rr_index = (self._rr_index + 1) % len(available)
        selected = available[self._rr_index]

        if selected.state is CircuitBreakerState.HALF_OPEN:
            selected.trial_in_progress = True

        return selected

    def get_active_key_config(self, now: datetime) -> LLMKeyConfig:
        return self._select_active_key_state(now).config

    def get_active_key(self, now: datetime) -> str:
        return self._select_active_key_state(now).api_key

    def record_success(
        self,
        api_key: str,
        *,
        latency_seconds: float = 0.0,
        now: datetime | None = None,
    ) -> None:
        key_state = self._find_key(api_key)
        if key_state is None:
            return

        key_state.last_latency_seconds = latency_seconds

        # Evaluate latency criteria
        if latency_seconds > self._max_acceptable_latency_seconds:
            key_state.consecutive_slow_requests += 1
            logger.warning(
                "Circuit breaker slow request detected on API key",
                extra={
                    "key_name": key_state.name,
                    "latency_seconds": latency_seconds,
                    "max_acceptable": self._max_acceptable_latency_seconds,
                    "consecutive_slow": key_state.consecutive_slow_requests,
                },
            )
            if key_state.consecutive_slow_requests >= self._slow_threshold:
                key_state.state = CircuitBreakerState.OPEN
                key_state.tripped_at = now or datetime.now(UTC)
                key_state.trial_in_progress = False
                logger.warning(
                    "Circuit breaker latency threshold exceeded; tripping key to OPEN",
                    extra={
                        "key_name": key_state.name,
                        "consecutive_slow": key_state.consecutive_slow_requests,
                        "threshold": self._slow_threshold,
                        "cooldown_seconds": self._cooldown_seconds,
                    },
                )
                return
        else:
            key_state.consecutive_slow_requests = 0

        if key_state.state is CircuitBreakerState.HALF_OPEN:
            logger.info(
                "Circuit breaker trial probe succeeded; transitioning key to CLOSED",
                extra={"key_name": key_state.name},
            )

        key_state.state = CircuitBreakerState.CLOSED
        key_state.consecutive_failures = 0
        key_state.tripped_at = None
        key_state.trial_in_progress = False

    def record_failure(self, api_key: str, error: Exception, now: datetime) -> None:
        key_state = self._find_key(api_key)
        if key_state is None:
            return

        key_state.consecutive_failures += 1
        key_state.trial_in_progress = False

        if key_state.state is CircuitBreakerState.HALF_OPEN:
            # In HALF_OPEN, single failure immediately re-trips to OPEN (trial retry count < 3)
            key_state.state = CircuitBreakerState.OPEN
            key_state.tripped_at = now
            logger.warning(
                "Circuit breaker trial probe failed; immediately tripping key to OPEN",
                extra={
                    "key_name": key_state.name,
                    "error": str(error),
                    "cooldown_seconds": self._cooldown_seconds,
                },
            )
            return

        if key_state.consecutive_failures >= self._failure_threshold:
            key_state.state = CircuitBreakerState.OPEN
            key_state.tripped_at = now
            logger.warning(
                "Circuit breaker threshold reached; tripping key to OPEN",
                extra={
                    "key_name": key_state.name,
                    "consecutive_failures": key_state.consecutive_failures,
                    "threshold": self._failure_threshold,
                    "error": str(error),
                    "cooldown_seconds": self._cooldown_seconds,
                },
            )

    def _find_key(self, api_key: str) -> KeyCircuitState | None:
        for k in self._keys:
            if k.api_key == api_key or k.name == api_key or k.raw_entry == api_key:
                return k
        return None
