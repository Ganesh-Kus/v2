"""Wave 1 contracts — provider rate-limit tables, category wiring, 429 feedback.

Covers the remediation plan G1/G2:

* ``limiter_from_table`` builds a multi-bucket limiter from the Dhan/Upstox/paper
  rate tables (per-bucket min-interval and 429 cooldown preserved).
* ``bucket_for_path`` classifies a provider URL+method into the correct bucket
  (quotes / historical / orders / admin) so the provider tables actually apply.
* A real server HTTP 429 triggers the bucket cooldown so the next request fails
  fast locally instead of hammering the provider.
* The Dhan/Upstox clients pass their category through to the injected
  ``ProviderHttpClient`` and the provider limiter is wired by ``from_fetch``.

No network, credentials, or legacy imports.
"""

from __future__ import annotations

import pytest

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.dhan_client import DhanApiClient
from tradex_v3.brokers.upstox_client import UpstoxApiClient
from tradex_v3.domain import Equity
from tradex_v3.domain.errors import RateLimitError
from tradex_v3.infra.provider_client import ProviderHttpClient
from tradex_v3.infra.rate_limit import (
    DHAN_RATE_LIMITS,
    PAPER_RATE_LIMITS,
    UPSTOX_RATE_LIMITS,
    MultiBucketRateLimiter,
    RateLimitConfig,
    TokenBucketRateLimiter,
    bucket_for_path,
    limiter_from_table,
)

# ---------------------------------------------------------------------------
# limiter_from_table
# ---------------------------------------------------------------------------


def test_limiter_from_dhan_table_preserves_bucket_limits() -> None:
    limiter = limiter_from_table(DHAN_RATE_LIMITS)

    quotes = limiter.get_bucket("quotes")
    assert isinstance(quotes, TokenBucketRateLimiter)
    assert quotes.rate == 1.0  # Dhan: 1 rps sustained on quotes
    assert quotes._config.capacity == 2  # Dhan: burst 2

    historical = limiter.get_bucket("historical")
    assert historical.rate == 5.0

    orders = limiter.get_bucket("orders")
    assert orders.rate == 10.0


def test_limiter_from_upstox_table_preserves_bucket_limits() -> None:
    limiter = limiter_from_table(UPSTOX_RATE_LIMITS)

    assert limiter.get_bucket("quotes").rate == 25.0
    assert limiter.get_bucket("orders").rate == 10.0
    assert limiter.get_bucket("historical").rate == 5.0


def test_limiter_from_paper_table_is_unthrottled() -> None:
    limiter = limiter_from_table(PAPER_RATE_LIMITS)

    assert limiter.get_bucket("quotes").rate == 1000.0
    # Many rapid acquires must all succeed for the paper broker.
    for _ in range(5):
        assert limiter.acquire("quotes") is True


def test_limiter_from_table_applies_min_interval_and_cooldown() -> None:
    limiter = limiter_from_table(DHAN_RATE_LIMITS)

    quotes = limiter.get_bucket("quotes")
    assert quotes._config.min_interval == 1.0  # Dhan quotes: 1000 ms
    assert quotes._config.cooldown_seconds == 130.0  # Dhan: 429 cooldown

    upstox_quotes = limiter_from_table(UPSTOX_RATE_LIMITS).get_bucket("quotes")
    assert upstox_quotes._config.min_interval == 0.04  # Upstox quotes: 40 ms
    assert upstox_quotes._config.cooldown_seconds == 60.0


# ---------------------------------------------------------------------------
# bucket_for_path
# ---------------------------------------------------------------------------


def test_bucket_for_path_classifies_dhan_endpoints() -> None:
    assert bucket_for_path("https://api.dhan.co/v2/marketfeed/quote", "POST") == "quotes"
    assert bucket_for_path("https://api.dhan.co/v2/marketfeed/ltp", "POST") == "quotes"
    assert bucket_for_path("https://api.dhan.co/v2/charts/intraday", "POST") == "historical"
    assert bucket_for_path("https://api.dhan.co/v2/orders", "POST") == "orders"
    assert bucket_for_path("https://api.dhan.co/v2/orders/123", "DELETE") == "orders"
    assert bucket_for_path("https://api.dhan.co/v2/fundlimit", "GET") == "admin"


def test_bucket_for_path_classifies_upstox_endpoints() -> None:
    assert bucket_for_path("https://api.upstox.com/v2/market-quote/quotes", "GET") == "quotes"
    assert bucket_for_path("https://api.upstox.com/v2/market-quote/ltp", "GET") == "quotes"
    assert (
        bucket_for_path("https://api.upstox.com/v2/historical-candle/NSE_EQ/1d/2026/2025", "GET")
        == "historical"
    )
    assert bucket_for_path("https://api-hft.upstox.com/v3/order/place", "POST") == "orders"
    assert bucket_for_path("https://api.upstox.com/v3/user/get-funds-and-margin", "GET") == "admin"


# ---------------------------------------------------------------------------
# Min-interval enforcement (existing semantics: acquire is non-blocking)
# ---------------------------------------------------------------------------


def test_dhan_quotes_min_interval_blocks_rapid_second_acquire() -> None:
    limiter = limiter_from_table(DHAN_RATE_LIMITS)

    assert limiter.acquire("quotes") is True
    assert limiter.acquire("quotes") is False  # within the 1000 ms window


def test_burst_capacity_is_enforced() -> None:
    limiter = MultiBucketRateLimiter(
        default=RateLimitConfig(rate_per_second=10.0, capacity=2),
        buckets={"orders": RateLimitConfig(rate_per_second=10.0, capacity=2)},
    )
    assert limiter.acquire("orders") is True
    assert limiter.acquire("orders") is True
    assert limiter.acquire("orders") is False  # burst exhausted


# ---------------------------------------------------------------------------
# Server-429 cooldown feedback
# ---------------------------------------------------------------------------


def test_server_429_triggers_bucket_cooldown() -> None:
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(url)
        return 429, {"error": "too many requests"}

    client = ProviderHttpClient(
        fetch=fetch,
        rate_config={"quotes": {"rate_per_second": 10.0, "capacity": 5, "cooldown_seconds": 60.0}},
    )

    # POST (like Dhan marketfeed/quote) — not auto-retried, so the 429 flows
    # straight back after feeding the bucket cooldown.
    status, body = client.request("POST", "/marketfeed/quote", category="quotes")
    assert status == 429
    assert "too many requests" in str(body)
    # The bucket must now be in cooldown: the next local acquire fails fast
    # instead of sending another request to the provider.
    status2, _ = client.request("POST", "/marketfeed/quote", category="quotes")
    assert status2 == 429
    assert calls == ["/marketfeed/quote"]  # provider hit exactly once


def test_429_cooldown_does_not_leak_across_buckets() -> None:
    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        if "marketfeed" in url:
            return 429, {"error": "too many requests"}
        return 200, {"ok": True}

    client = ProviderHttpClient(
        fetch=fetch,
        rate_config={
            "quotes": {"rate_per_second": 10.0, "capacity": 5, "cooldown_seconds": 60.0},
            "admin": {"rate_per_second": 10.0, "capacity": 5, "cooldown_seconds": 60.0},
        },
    )

    status, _ = client.request("POST", "/marketfeed/quote", category="quotes")
    assert status == 429
    # admin bucket is untouched — its own request still goes through.
    status2, body2 = client.request("GET", "/fundlimit", category="admin")
    assert status2 == 200
    assert body2 == {"ok": True}
    # quotes bucket remains in cooldown.
    status3, _ = client.request("POST", "/marketfeed/quote", category="quotes")
    assert status3 == 429


# ---------------------------------------------------------------------------
# Client wiring: category passed + provider limiter used by from_fetch
# ---------------------------------------------------------------------------


def test_dhan_client_quote_passes_quotes_category() -> None:
    calls: list[tuple[str, str]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url))
        return 200, {"data": {"NSE_EQ": {"2885": {"last_price": 100, "volume": 1, "depth": {}}}}}

    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "2885"})
    client = DhanApiClient.from_fetch(fetch=fetch, registry=registry, client_id="client-1")

    quote = client.get_quote(instrument)

    assert quote.ltp.value == 100
    assert calls == [("POST", "https://api.dhan.co/v2/marketfeed/quote")]
    # The category must be the quotes bucket, which has a 1000 ms min interval —
    # so an immediate second read is refused locally without hitting the fetch.
    with pytest.raises(RateLimitError):
        client.get_quote(instrument)
    assert len(calls) == 1


def test_upstox_client_quote_passes_quotes_category() -> None:
    calls: list[tuple[str, str]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url))
        return 200, {"data": {"NSE_EQ|INE002A01018": {"last_price": 200, "volume": 1, "depth": {}}}}

    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    client = UpstoxApiClient.from_fetch(fetch=fetch, registry=registry, access_token="token")

    quote = client.get_quote(instrument)

    assert quote.ltp.value == 200
    assert calls[0] == ("GET", "https://api.upstox.com/v2/market-quote/quotes")


def test_dhan_client_history_passes_historical_category() -> None:
    calls: list[tuple[str, str]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url))
        return 200, {
            "data": {
                "open": [100],
                "high": [102],
                "low": [99],
                "close": [101],
                "volume": [5],
                "timestamp": [1785575700],
            }
        }

    from datetime import UTC, datetime

    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "2885"})
    client = DhanApiClient.from_fetch(fetch=fetch, registry=registry, client_id="client-1")

    series = client.history(
        instrument,
        "1d",
        datetime(2026, 8, 1, tzinfo=UTC),
        datetime(2026, 8, 2, tzinfo=UTC),
    )

    assert len(series.candles) == 1
    assert calls[0] == ("POST", "https://api.dhan.co/v2/charts/historical")
