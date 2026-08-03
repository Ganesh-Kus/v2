"""Composable provider HTTP client (N2/N4-N7).

The client deliberately accepts an injected ``fetch`` callable. This keeps all
transport behavior testable without credentials while allowing a real Dhan or
Upstox connection to supply its HTTP implementation later.

Caching: when ``cache_ttl_seconds > 0`` cacheable reads (safe methods, or
explicit ``cache_read=True`` for provider POST reads such as Dhan quote/history)
are served from a bounded in-memory ``ReadCache``. Order writes are never cached
and never auto-retried.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from tradex_v3.infra.cache import ReadCache
from tradex_v3.infra.circuit_breaker import CircuitBreaker, CircuitBreakerConfig
from tradex_v3.infra.rate_limit import (
    MultiBucketRateLimiter,
    RateLimitConfig,
    bucket_for_path,
)
from tradex_v3.infra.retry import RetryableHttpClient, RetryConfig
from tradex_v3.infra.transport import Fetch, HttpTransport

_SAFE_METHODS = frozenset({"GET", "HEAD"})
_SUCCESS_STATUS = frozenset(range(200, 300))


def _config_for(row: object) -> RateLimitConfig:
    if isinstance(row, RateLimitConfig):
        return row
    return RateLimitConfig(**dict(row)) if isinstance(row, Mapping) else RateLimitConfig()


class ProviderHttpClient:
    """HTTP pipeline: rate limit -> retry -> circuit breaker -> auth transport."""

    def __init__(
        self,
        *,
        fetch: Fetch,
        token_provider: Callable[[], str] | None = None,
        on_auth_failure: Callable[[str], None] | None = None,
        auth_headers: Callable[[str | None], Mapping[str, str]] | None = None,
        token_rejection: Callable[[int, object], bool] | None = None,
        rate_config: dict[str, RateLimitConfig | Mapping[str, object]] | None = None,
        rate_limiter: MultiBucketRateLimiter | None = None,
        retry_max_attempts: int = 3,
        retry_base_delay: float = 0.1,
        retry_max_delay: float = 5.0,
        retry_jitter: float = 0.1,
        circuit_failure_threshold: int = 5,
        circuit_cooldown_seconds: float = 30.0,
        cache_ttl_seconds: float = 0.0,
        cache_max_entries: int = 1024,
    ) -> None:
        if rate_limiter is not None:
            self._limiter = rate_limiter
        else:
            buckets: dict[str, RateLimitConfig] = {}
            for name, config in (rate_config or {}).items():
                buckets[name] = _config_for(config)
            default_config = RateLimitConfig()
            self._limiter = MultiBucketRateLimiter(default_config, buckets)
        self._transport = HttpTransport(
            fetch=fetch,
            token_provider=token_provider,
            on_auth_failure=on_auth_failure,
            auth_headers=auth_headers,
            token_rejection=token_rejection,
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
        self._cache_ttl = cache_ttl_seconds
        self._cache: ReadCache | None = (
            ReadCache(max_entries=cache_max_entries) if cache_ttl_seconds > 0 else None
        )

    def _send_with_limits(self, method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        category = str(kwargs.pop("category", bucket_for_path(url, method)))
        # A local limiter refusal (min-interval / exhausted bucket / cooldown)
        # fails fast without touching the fetch and WITHOUT extending the
        # bucket cooldown — only a real server 429 feeds back (mirrors v2).
        if not self._limiter.acquire(category):
            return 429, {"error": "local rate limit"}
        status, body = self._breaker.request(method, url, **kwargs)
        # A real server 429 feeds back into the limiter so the bucket backs off
        # instead of hammering the provider (G2, mirrors v2 transport).
        if status == 429:
            self._limiter.trigger_cooldown(category)
        return status, body

    @staticmethod
    def _cache_key(method: str, url: str, kwargs: dict[str, Any]) -> str:
        """Deterministic key from the request shape; headers/tokens excluded."""
        parts: list[str] = [method.upper(), url]
        for name in ("params", "json"):
            value = kwargs.get(name)
            if value is not None:
                parts.append(f"{name}={json.dumps(value, sort_keys=True, default=str)}")
        return "|".join(parts)

    def _should_cache(self, method: str, cache_read: bool | None) -> bool:
        if self._cache is None or cache_read is False:
            return False
        return cache_read is True or method.upper() in _SAFE_METHODS

    def request(
        self,
        method: str,
        url: str,
        *,
        category: str = "default",
        cache_read: bool | None = None,
        safe_auth_retry: bool = False,
        **kwargs: Any,
    ) -> tuple[int, object]:
        use_cache = self._should_cache(method, cache_read)
        key = self._cache_key(method, url, kwargs) if use_cache else None
        if key is not None:
            cached = self._cache.get(key)  # type: ignore[union-attr]
            if cached is not None:
                return cached
        # Cacheability and auth replay are independent contracts. Provider
        # clients must explicitly mark a non-GET read safe to replay; writes
        # remain one-shot even if a caller accidentally enables caching.
        if safe_auth_retry:
            kwargs["safe_auth_retry"] = True
        result = self._retry.request(method, url, category=category, **kwargs)
        if key is not None and isinstance(result, tuple) and result[0] in _SUCCESS_STATUS:
            self._cache.set(key, result, ttl_seconds=self._cache_ttl)  # type: ignore[union-attr]
        return result

    def get(self, url: str, *, category: str = "default", **kwargs: Any) -> tuple[int, object]:
        return self.request("GET", url, category=category, **kwargs)

    def post(self, url: str, *, category: str = "default", **kwargs: Any) -> tuple[int, object]:
        return self.request("POST", url, category=category, **kwargs)

    def put(self, url: str, *, category: str = "default", **kwargs: Any) -> tuple[int, object]:
        return self.request("PUT", url, category=category, **kwargs)

    def delete(self, url: str, *, category: str = "default", **kwargs: Any) -> tuple[int, object]:
        return self.request("DELETE", url, category=category, **kwargs)

    def invalidate_cache(self) -> None:
        """Drop all cached read responses (e.g. after an order fill)."""
        if self._cache is not None:
            self._cache.invalidate()

    @property
    def cache_stats(self) -> dict[str, int]:
        if self._cache is None:
            return {"hits": 0, "misses": 0, "size": 0}
        return {
            "hits": self._cache.hits,
            "misses": self._cache.misses,
            "size": self._cache.size,
        }

    @property
    def circuit_state(self) -> object:
        return self._breaker.state


__all__ = ["ProviderHttpClient"]
