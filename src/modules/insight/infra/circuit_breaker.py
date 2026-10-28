import logging
from datetime import datetime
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


class KeyCircuitState:
    def __init__(self, api_key: str, *, name: str | None = None) -> None:
        self.api_key = api_key
        self.state = CircuitBreakerState.CLOSED
        self.consecutive_failures = 0
        self.tripped_at: datetime | None = None
        self.trial_in_progress = False
        self.name = name if name is not None else self.masked_key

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
        failure_threshold: int = 3,
        cooldown_seconds: float = 300.0,
    ) -> None:
        if not api_keys:
            raise ValueError("at least one API key must be provided")

        if isinstance(api_keys, dict):
            self._keys = [
                KeyCircuitState(api_key=key, name=name)
                for name, key in api_keys.items()
            ]
        else:
            self._keys = [
                KeyCircuitState(api_key=k, name=f"key_{i + 1}")
                for i, k in enumerate(api_keys)
            ]
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._rr_index = 0

    @property
    def keys(self) -> list[KeyCircuitState]:
        return self._keys

    def get_active_key(self, now: datetime) -> str:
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

        return selected.api_key

    def record_success(self, api_key: str) -> None:
        key_state = self._find_key(api_key)
        if key_state is None:
            return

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
            if k.api_key == api_key or k.name == api_key:
                return k
        return None
