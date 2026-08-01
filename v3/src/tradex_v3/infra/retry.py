"""Retry — exponential backoff + jitter, safe-vs-write classification (N5, D-22)."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_RETRYABLE_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def retryable(method: str) -> bool:
    """Reads are safe to retry automatically; writes are not (N5)."""
    return method.strip().upper() in _SAFE_METHODS


class RetryExhaustedError(RuntimeError):
    """Raised when every retry attempt returned a retryable status."""


@dataclass(frozen=True, slots=True)
class RetryConfig:
    max_attempts: int = 3
    base_delay: float = 0.1
    max_delay: float = 5.0
    jitter: float = 0.1


class RetryableHttpClient:
    """Wraps a ``send(method, url, **kwargs) -> (status, body)`` callable.

    Retries safe methods on retryable statuses with exponential backoff + jitter.
    """

    def __init__(
        self,
        config: RetryConfig,
        send: Callable[..., tuple[int, Any]] | None = None,
    ) -> None:
        self._config = config
        self._send = send

    def request(self, method: str, url: str, **kwargs: object) -> tuple[int, object]:
        if self._send is None:
            raise TypeError("RetryableHttpClient requires a send callable")
        attempts = 0
        while True:
            attempts += 1
            status, body = self._send(method, url, **kwargs)
            if status not in _RETRYABLE_STATUSES or not retryable(method):
                return status, body
            if attempts >= self._config.max_attempts:
                raise RetryExhaustedError(
                    f"retry exhausted after {attempts} attempts for {method} {url}"
                )
            delay = self._calc_delay(attempts)
            if delay > 0:
                time.sleep(delay)

    def _calc_delay(self, attempt: int) -> float:
        base = min(self._config.max_delay, self._config.base_delay * (2 ** (attempt - 1)))
        if self._config.jitter > 0:
            base += random.uniform(0, self._config.jitter)
        return base


__all__ = ["RetryConfig", "RetryExhaustedError", "RetryableHttpClient", "retryable"]
