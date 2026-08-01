"""Circuit breaker — fail fast while OPEN, reset after cooldown (N6, D-22)."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class CircuitState(StrEnum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


@dataclass(frozen=True, slots=True)
class CircuitBreakerConfig:
    failure_threshold: int = 5
    cooldown_seconds: float = 30.0
    half_open_max: int = 1


class CircuitBreakerOpenError(RuntimeError):
    """Raised when the breaker is OPEN and a request fails fast."""


class CircuitBreaker:
    """Wraps ``send(method, url, **kwargs) -> (status, body)`` with state tracking."""

    def __init__(
        self,
        config: CircuitBreakerConfig,
        send: Callable[..., tuple[int, Any]] | None = None,
    ) -> None:
        self._config = config
        self._send = send
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self._half_open_probes = 0

    @property
    def state(self) -> CircuitState:
        return self._state

    def request(self, method: str, url: str, **kwargs: object) -> tuple[int, object]:
        if self._send is None:
            raise TypeError("CircuitBreaker requires a send callable")
        if self._state is CircuitState.OPEN:
            if not self._should_attempt_reset():
                raise CircuitBreakerOpenError(f"circuit open for {method} {url}")
            self._state = CircuitState.HALF_OPEN
            self._half_open_probes = 0
        if self._state is CircuitState.HALF_OPEN:
            if self._half_open_probes >= self._config.half_open_max:
                raise CircuitBreakerOpenError(f"half-open probe limit for {method} {url}")
            self._half_open_probes += 1
        status, body = self._send(method, url, **kwargs)
        if status >= 500:
            self._on_failure()
        else:
            self._on_success()
        return status, body

    def _should_attempt_reset(self) -> bool:
        return time.monotonic() - self._opened_at >= self._config.cooldown_seconds

    def _maybe_reset(self) -> bool:
        """Internal: allow a probe when the cooldown has elapsed (test hook)."""
        if self._state is CircuitState.OPEN and self._should_attempt_reset():
            self._state = CircuitState.HALF_OPEN
            self._half_open_probes = 0
            return True
        return False

    def _on_success(self) -> None:
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._half_open_probes = 0

    def _on_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._config.failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = time.monotonic()


__all__ = ["CircuitBreaker", "CircuitBreakerConfig", "CircuitBreakerOpenError", "CircuitState"]
