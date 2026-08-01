"""Composable provider HTTP client (N2/N4-N7).

The client deliberately accepts an injected ``fetch`` callable. This keeps all
transport behavior testable without credentials while allowing a real Dhan or
Upstox connection to supply its HTTP implementation later.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from tradex_v3.infra.circuit_breaker import CircuitBreaker, CircuitBreakerConfig
from tradex_v3.infra.rate_limit import MultiBucketRateLimiter, RateLimitConfig
from tradex_v3.infra.retry import RetryableHttpClient, RetryConfig
from tradex_v3.infra.transport import Fetch, HttpTransport


class ProviderHttpClient:
    """HTTP pipeline: rate limit -> retry -> circuit breaker -> auth transport."""

    def __init__(
        self,
        *,
        fetch: Fetch,
        token_provider: Callable[[], str] | None = None,
        on_auth_failure: Callable[[str], None] | None = None,
        rate_config: dict[str, RateLimitConfig | dict[str, float | int]] | None = None,
        retry_max_attempts: int = 3,
        retry_base_delay: float = 0.1,
        retry_max_delay: float = 5.0,
        retry_jitter: float = 0.1,
        circuit_failure_threshold: int = 5,
        circuit_cooldown_seconds: float = 30.0,
    ) -> None:
        buckets: dict[str, RateLimitConfig] = {}
        for name, config in (rate_config or {}).items():
            if isinstance(config, RateLimitConfig):
                buckets[name] = config
            else:
                buckets[name] = RateLimitConfig(**config)
        default_config = RateLimitConfig()
        self._limiter = MultiBucketRateLimiter(default_config, buckets)
        self._transport = HttpTransport(
            fetch=fetch,
            token_provider=token_provider,
            on_auth_failure=on_auth_failure,
        )
        self._breaker = CircuitBreaker(
            CircuitBreakerConfig(
                failure_threshold=circuit_failure_threshold,
                cooldown_seconds=circuit_cooldown_seconds,
            ),
            send=self._transport.request,
        )
        self._retry = RetryableHttpClient(
            RetryConfig(
                max_attempts=retry_max_attempts,
                base_delay=retry_base_delay,
                max_delay=retry_max_delay,
                jitter=retry_jitter,
            ),
            send=self._send_with_limits,
        )

    def _send_with_limits(self, method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        category = str(kwargs.pop("category", "default"))
        if not self._limiter.acquire(category):
            self._limiter.trigger_cooldown(category)
            return 429, {"error": "local rate limit"}
        return self._breaker.request(method, url, **kwargs)

    def request(
        self,
        method: str,
        url: str,
        *,
        category: str = "default",
        **kwargs: Any,
    ) -> tuple[int, object]:
        return self._retry.request(method, url, category=category, **kwargs)

    def get(self, url: str, *, category: str = "default", **kwargs: Any) -> tuple[int, object]:
        return self.request("GET", url, category=category, **kwargs)

    def post(self, url: str, *, category: str = "default", **kwargs: Any) -> tuple[int, object]:
        return self.request("POST", url, category=category, **kwargs)

    def put(self, url: str, *, category: str = "default", **kwargs: Any) -> tuple[int, object]:
        return self.request("PUT", url, category=category, **kwargs)

    def delete(self, url: str, *, category: str = "default", **kwargs: Any) -> tuple[int, object]:
        return self.request("DELETE", url, category=category, **kwargs)

    @property
    def circuit_state(self) -> object:
        return self._breaker.state


__all__ = ["ProviderHttpClient"]
