"""Rate limiting — token bucket, rolling window, multi-bucket (N4, D-22).

Wave 1 (G1/G2): provider-specific rate tables (mirrored from the proven v2
``src/plugins/brokers/common/rate_limit.py``), ``limiter_from_table``, and
``bucket_for_path`` so Dhan/Upstox requests land in the correct bucket with the
correct min-interval and 429 cooldown.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Provider rate-limit tables (values mirrored from v2 src/.../rate_limit.py)
# ---------------------------------------------------------------------------

DHAN_RATE_LIMITS: dict[str, dict[str, float | int | tuple[tuple[int, float], ...]]] = {
    "orders": {
        "rate_per_second": 10.0,
        "capacity": 20,
        "min_interval": 0.1,
        "cooldown_seconds": 130.0,
        "extra_windows": ((250, 60.0), (7000, 86400.0)),
    },
    "quotes": {
        "rate_per_second": 1.0,
        "capacity": 2,
        "min_interval": 1.0,
        "cooldown_seconds": 130.0,
    },
    "historical": {
        "rate_per_second": 5.0,
        "capacity": 10,
        "min_interval": 0.2,
        "cooldown_seconds": 130.0,
    },
    "options_historical": {
        "rate_per_second": 2.0,
        "capacity": 3,
        "min_interval": 0.5,
        "cooldown_seconds": 130.0,
    },
    "expired_historical": {
        "rate_per_second": 5.0,
        "capacity": 10,
        "min_interval": 0.2,
        "cooldown_seconds": 60.0,
    },
    "admin": {
        "rate_per_second": 10.0,
        "capacity": 20,
        "min_interval": 0.1,
        "cooldown_seconds": 130.0,
    },
}

UPSTOX_RATE_LIMITS: dict[str, dict[str, float | int | tuple[tuple[int, float], ...]]] = {
    "orders": {
        "rate_per_second": 10.0,
        "capacity": 20,
        "min_interval": 0.1,
        "cooldown_seconds": 60.0,
        "extra_windows": ((500, 60.0), (2000, 1800.0)),
    },
    "quotes": {
        "rate_per_second": 25.0,
        "capacity": 50,
        "min_interval": 0.04,
        "cooldown_seconds": 60.0,
    },
    "historical": {
        "rate_per_second": 5.0,
        "capacity": 10,
        "min_interval": 0.2,
        "cooldown_seconds": 60.0,
    },
    "option_chain": {
        "rate_per_second": 5.0,
        "capacity": 10,
        "min_interval": 0.2,
        "cooldown_seconds": 60.0,
    },
    "funds": {
        "rate_per_second": 5.0,
        "capacity": 10,
        "min_interval": 0.2,
        "cooldown_seconds": 60.0,
    },
    "positions": {
        "rate_per_second": 5.0,
        "capacity": 10,
        "min_interval": 0.2,
        "cooldown_seconds": 60.0,
    },
    "holdings": {
        "rate_per_second": 2.0,
        "capacity": 5,
        "min_interval": 0.5,
        "cooldown_seconds": 60.0,
    },
    "options_historical": {
        "rate_per_second": 5.0,
        "capacity": 10,
        "min_interval": 0.2,
        "cooldown_seconds": 60.0,
    },
    "expired_historical": {
        "rate_per_second": 5.0,
        "capacity": 10,
        "min_interval": 0.2,
        "cooldown_seconds": 60.0,
    },
    "admin": {
        "rate_per_second": 10.0,
        "capacity": 20,
        "min_interval": 0.1,
        "cooldown_seconds": 60.0,
    },
}

PAPER_RATE_LIMITS: dict[str, dict[str, float | int | tuple[tuple[int, float], ...]]] = {
    "orders": {
        "rate_per_second": 1000.0,
        "capacity": 1000,
        "min_interval": 0.0,
        "cooldown_seconds": 0.0,
    },
    "quotes": {
        "rate_per_second": 1000.0,
        "capacity": 1000,
        "min_interval": 0.0,
        "cooldown_seconds": 0.0,
    },
    "historical": {
        "rate_per_second": 1000.0,
        "capacity": 1000,
        "min_interval": 0.0,
        "cooldown_seconds": 0.0,
    },
    "admin": {
        "rate_per_second": 1000.0,
        "capacity": 1000,
        "min_interval": 0.0,
        "cooldown_seconds": 0.0,
    },
}

_RATE_TABLES_BY_PROVIDER: dict[str, Mapping[str, object]] = {
    "dhan": DHAN_RATE_LIMITS,
    "upstox": UPSTOX_RATE_LIMITS,
    "paper": PAPER_RATE_LIMITS,
}


def table_for_provider(
    provider: str,
) -> dict[str, dict[str, float | int | tuple[tuple[int, float], ...]]]:
    """Return the rate-limit table for a provider name (dhan/upstox/paper)."""
    name = (provider or "paper").strip().lower()
    table = _RATE_TABLES_BY_PROVIDER.get(name)
    if table is None:
        raise ValueError(f"unknown rate-limit provider: {provider!r}")
    return table  # type: ignore[return-value]


def limiter_from_table(
    table: Mapping[str, Mapping[str, object]],
) -> MultiBucketRateLimiter:
    """Build a :class:`MultiBucketRateLimiter` from a provider rate table.

    Each bucket row supports ``rate_per_second``, ``capacity``,
    ``min_interval`` (seconds), ``cooldown_seconds``, and optional
    ``extra_windows`` (``((max_requests, window_seconds), ...)``) enforced by
    rolling-window counters.
    """
    buckets: dict[str, RateLimitConfig] = {}
    extra_windows: dict[str, list[tuple[int, float]]] = {}
    for name, row in table.items():
        if not isinstance(row, Mapping):
            continue
        config = RateLimitConfig(
            rate_per_second=float(row.get("rate_per_second", 5.0)),
            capacity=int(row.get("capacity", 10)),
            min_interval=float(row.get("min_interval", 0.0)),
            cooldown_seconds=float(row.get("cooldown_seconds", 60.0)),
        )
        buckets[name] = config
        raw_windows = row.get("extra_windows")
        if isinstance(raw_windows, tuple):
            extra_windows[name] = [
                (int(max_req), float(window_s)) for max_req, window_s in raw_windows
            ]
    return MultiBucketRateLimiter(
        default=RateLimitConfig(),
        buckets=buckets,
        extra_windows=extra_windows if extra_windows else None,
    )


def limiter_for_provider(provider: str) -> MultiBucketRateLimiter:
    """Build the provider-tuned limiter (dhan/upstox/paper)."""
    return limiter_from_table(table_for_provider(provider))


def bucket_for_path(path: str, method: str) -> str:
    """Classify a provider URL+method into the correct rate-limit bucket.

    Mirrors v2 ``default_bucket_for_path``: order endpoints -> ``orders``,
    historical/charts -> ``historical``, quote/ltp/marketfeed/market-quote/depth
    -> ``quotes``; GETs fall back to ``admin`` and other writes to ``orders``.
    """
    lower = path.lower()
    if any(part in lower for part in ("/order", "/super", "/forever", "/exit", "/edis")):
        return "orders"
    if any(part in lower for part in ("/historical", "/charts", "/candle")):
        return "historical"
    if any(part in lower for part in ("/quote", "/ltp", "/marketfeed", "/market-quote", "/depth")):
        return "quotes"
    return "admin" if method.upper() == "GET" else "orders"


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
        extra_windows: dict[str, list[tuple[int, float]]] | None = None,
    ) -> None:
        self._default_cfg = default
        self._buckets: dict[str, TokenBucketRateLimiter] = {
            name: TokenBucketRateLimiter(cfg) for name, cfg in (buckets or {}).items()
        }
        self._rolling: dict[str, list[RollingWindowCounter]] = {
            name: [RollingWindowCounter(max_req, window_s) for max_req, window_s in windows]
            for name, windows in (extra_windows or {}).items()
        }

    def categories(self) -> list[str]:
        return list(self._buckets)

    def get_bucket(self, category: str) -> TokenBucketRateLimiter:
        return self._resolve(category)

    def acquire(self, category: str, tokens: int = 1, timeout: float | None = None) -> bool:
        rolling = self._rolling.get(category)
        if rolling:
            for counter in rolling:
                if not counter.acquire(timeout):
                    return False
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
    "DHAN_RATE_LIMITS",
    "MultiBucketRateLimiter",
    "PAPER_RATE_LIMITS",
    "RateLimitConfig",
    "RollingWindowCounter",
    "TokenBucketRateLimiter",
    "UPSTOX_RATE_LIMITS",
    "bucket_for_path",
    "limiter_for_provider",
    "limiter_from_table",
    "table_for_provider",
]
