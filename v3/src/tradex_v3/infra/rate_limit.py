"""Rate limiting — token bucket, rolling window, multi-bucket (N4, D-22)."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RateLimitConfig:
    rate_per_second: float = 5.0
    capacity: int = 10
    min_interval: float = 0.0
    cooldown_seconds: float = 60.0


def _monotonic() -> float:
    return time.monotonic()


class TokenBucketRateLimiter:
    def __init__(self, config: RateLimitConfig) -> None:
        self._config = config
        self._tokens = float(config.capacity)
        self._last_refill = _monotonic()
        self._last_acquire = 0.0
        self._cooldown_until = 0.0
        self._lock = threading.Lock()

    @property
    def rate(self) -> float:
        return self._config.rate_per_second

    @rate.setter
    def rate(self, value: float) -> None:
        self._config = RateLimitConfig(
            rate_per_second=value,
            capacity=self._config.capacity,
            min_interval=self._config.min_interval,
            cooldown_seconds=self._config.cooldown_seconds,
        )

    def trigger_cooldown(self) -> None:
        with self._lock:
            self._cooldown_until = _monotonic() + self._config.cooldown_seconds

    def acquire(self, tokens: int = 1, timeout: float | None = None) -> bool:
        del timeout  # blocking waits are out of scope for the sync limiter
        with self._lock:
            if _monotonic() < self._cooldown_until:
                return False
            now = _monotonic()
            if now - self._last_acquire < self._config.min_interval:
                return False
            self._refill()
            if self._tokens >= tokens:
                self._tokens -= tokens
                self._last_acquire = now
                return True
            return False

    def _refill(self) -> None:
        now = _monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(
            float(self._config.capacity),
            self._tokens + elapsed * self._config.rate_per_second,
        )
        self._last_refill = now

    def reduce_rate(self, factor: float) -> None:
        with self._lock:
            self.rate = self.rate * max(0.0, factor)


class RollingWindowCounter:
    def __init__(self, max_requests: int, window_seconds: float) -> None:
        self._max = max_requests
        self._window = window_seconds
        self._hits: deque[float] = deque()

    def acquire(self, timeout: float | None = None) -> bool:
        del timeout
        self._prune()
        if len(self._hits) >= self._max:
            return False
        self._hits.append(_monotonic())
        return True

    def _prune(self) -> None:
        cutoff = _monotonic() - self._window
        while self._hits and self._hits[0] < cutoff:
            self._hits.popleft()


class MultiBucketRateLimiter:
    def __init__(
        self,
        default: RateLimitConfig,
        buckets: dict[str, RateLimitConfig] | None = None,
    ) -> None:
        self._default_cfg = default
        self._buckets: dict[str, TokenBucketRateLimiter] = {
            name: TokenBucketRateLimiter(cfg) for name, cfg in (buckets or {}).items()
        }

    def categories(self) -> list[str]:
        return list(self._buckets)

    def get_bucket(self, category: str) -> TokenBucketRateLimiter:
        return self._resolve(category)

    def acquire(self, category: str, tokens: int = 1, timeout: float | None = None) -> bool:
        return self._resolve(category).acquire(tokens, timeout)

    def reduce_rate(self, category: str, factor: float) -> None:
        self._resolve(category).reduce_rate(factor)

    def trigger_cooldown(self, category: str) -> None:
        self._resolve(category).trigger_cooldown()

    def _resolve(self, category: str) -> TokenBucketRateLimiter:
        bucket = self._buckets.get(category)
        if bucket is None:
            bucket = TokenBucketRateLimiter(self._default_cfg)
            self._buckets[category] = bucket
        return bucket


__all__ = [
    "MultiBucketRateLimiter",
    "RateLimitConfig",
    "RollingWindowCounter",
    "TokenBucketRateLimiter",
]
