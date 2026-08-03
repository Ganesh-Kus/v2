"""Pending-edge contracts for v3 coverage and behavioral hardening.

These tests target meaningful failure/edge behavior rather than merely importing
modules: empty scanner data, invalid analytics inputs, atomic wire registration,
rate/retry/transport/token failure paths, datalake empty surfaces, and generic
serialization coercion.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from uuid import UUID

import pytest

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.analytics.indicators import ema, rsi, sma
from tradex_v3.analytics.options import black_scholes_call, intrinsic_call
from tradex_v3.analytics.reports import max_drawdown, sharpe
from tradex_v3.datalake.catalog import DataCatalog
from tradex_v3.datalake.mcp_server import DatalakeMcpServer
from tradex_v3.domain import (
    OHLC,
    Candle,
    Equity,
    HistoricalSeries,
    InstrumentId,
    Price,
    Quantity,
    Timeframe,
)
from tradex_v3.domain.errors import CapabilityNotSupportedError, SDKError
from tradex_v3.domain.serialization import Serializable
from tradex_v3.domain.strategy import Condition, ScannerDefinition
from tradex_v3.infra.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerOpenError,
)
from tradex_v3.infra.rate_limit import (
    MultiBucketRateLimiter,
    RateLimitConfig,
    TokenBucketRateLimiter,
)
from tradex_v3.infra.retry import RetryableHttpClient, RetryConfig
from tradex_v3.infra.token_lifecycle import DurableTokenManager, TokenRefreshScheduler
from tradex_v3.infra.transport import HttpTransport
from tradex_v3.strategy.scanner import ScannerEngine

# ---------------------------------------------------------------------------
# Scanner and analytics edges
# ---------------------------------------------------------------------------


def _empty_series(instrument: Equity) -> HistoricalSeries:
    now = datetime(2026, 8, 1, tzinfo=UTC)
    return HistoricalSeries(
        instrument=instrument,
        timeframe=Timeframe.D1,
        candles=[],
        start=now,
        end=now,
    )


class _EmptyMarket:
    def history(
        self,
        instrument: object,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        return _empty_series(
            instrument if isinstance(instrument, Equity) else Equity.of("NSE", "X")
        )


def test_scanner_empty_history_scores_zero_without_indicator_call() -> None:
    instrument = Equity.of("NSE", "RELIANCE")
    definition = ScannerDefinition(
        universe=[instrument],
        conditions=[Condition(name="close", operator=">", threshold=1.0)],
    )

    result = ScannerEngine(_EmptyMarket()).run(definition)[0]

    assert result.score == 0.0
    assert result.matched_conditions == []
    assert result.indicator_values == {"close": 0.0}


def test_scanner_invalid_operator_and_threshold_do_not_match() -> None:
    instrument = Equity.of("NSE", "RELIANCE")
    definition = ScannerDefinition(
        universe=[instrument],
        conditions=[
            Condition(name="close", operator="???", threshold=1.0),
            Condition(name="close", operator=">", threshold=None),
        ],
    )

    result = ScannerEngine(_EmptyMarket()).run(definition)[0]

    assert result.score == 0.0
    assert result.matched_conditions == []


def test_scanner_ties_are_sorted_by_symbol() -> None:
    class _Market:
        def history(
            self,
            instrument: Equity,
            timeframe: Timeframe,
            start: datetime,
            end: datetime,
        ) -> HistoricalSeries:
            return _empty_series(instrument)

    instruments = [Equity.of("NSE", "TCS"), Equity.of("NSE", "RELIANCE")]
    results = ScannerEngine(_Market()).run(ScannerDefinition(universe=instruments))

    assert [result.instrument.symbol for result in results] == ["RELIANCE", "TCS"]
    assert [result.rank for result in results] == [1, 2]


def test_scanner_unknown_indicator_is_capability_loud() -> None:
    instrument = Equity.of("NSE", "RELIANCE")
    candle = Candle(
        instrument=instrument,
        timeframe=Timeframe.D1,
        ohlc=OHLC(
            open=Price(value=Decimal("99")),
            high=Price(value=Decimal("101")),
            low=Price(value=Decimal("98")),
            close=Price(value=Decimal("100")),
        ),
        volume=Quantity(value=Decimal("10")),
        timestamp=datetime(2026, 8, 1, tzinfo=UTC),
    )

    class _Market:
        def history(
            self,
            instrument: Equity,
            timeframe: Timeframe,
            start: datetime,
            end: datetime,
        ) -> HistoricalSeries:
            return HistoricalSeries(
                instrument=instrument,
                timeframe=timeframe,
                candles=[candle],
                start=candle.timestamp,
                end=candle.timestamp,
            )

    definition = ScannerDefinition(
        universe=[instrument],
        conditions=[Condition(name="unknown_indicator", operator=">", threshold=0.0)],
    )
    with pytest.raises(CapabilityNotSupportedError):
        ScannerEngine(_Market()).run(definition)


def test_indicator_short_inputs_and_option_expiry_edges() -> None:
    assert sma([], 3) == []
    assert ema([1.0], 2) == []
    assert rsi([1.0], 14) == []
    assert rsi([1.0, 1.0, 1.0], 2) == [100.0]
    assert sharpe([100.0]) == 0.0
    assert max_drawdown([]) == 0.0
    assert intrinsic_call(95.0, 100.0) == 0.0
    assert black_scholes_call(105.0, 100.0, 0.0, 0.05, 0.2) == 5.0
    assert black_scholes_call(105.0, 100.0, 1.0, 0.05, 0.0) == 5.0


# ---------------------------------------------------------------------------
# Wire registry atomicity
# ---------------------------------------------------------------------------


def test_wire_bulk_registration_is_atomic_on_collision() -> None:
    registry = InstrumentRegistry()
    registry.register(
        InstrumentId.equity("NSE", "BASE"),
        {"key": "NSE_EQ|BASE"},
    )

    with pytest.raises(SDKError):
        registry.register_bulk(
            [
                {"symbol": "NEW", "exchange": "NSE", "key": "NSE_EQ|NEW"},
                {"symbol": "OTHER", "exchange": "NSE", "key": "NSE_EQ|BASE"},
            ]
        )

    assert registry.reverse_instrument_key("NSE_EQ|NEW") is None
    assert registry.reverse_instrument_key("NSE_EQ|BASE") == InstrumentId.equity("NSE", "BASE")


def test_wire_bulk_replacement_removes_stale_provider_key() -> None:
    registry = InstrumentRegistry()
    instrument = InstrumentId.equity("NSE", "RELIANCE")
    registry.register_bulk([{"symbol": "RELIANCE", "exchange": "NSE", "key": "old-key"}])

    registry.register_bulk([{"symbol": "RELIANCE", "exchange": "NSE", "key": "new-key"}])

    assert registry.reverse_instrument_key("old-key") is None
    assert registry.reverse_instrument_key("new-key") == instrument
    assert registry.provider_key(instrument) == "new-key"


# ---------------------------------------------------------------------------
# Infrastructure failure and fallback paths
# ---------------------------------------------------------------------------


def test_rate_limiter_min_interval_and_dynamic_bucket() -> None:
    limiter = TokenBucketRateLimiter(
        RateLimitConfig(rate_per_second=100.0, capacity=2, min_interval=60.0)
    )
    assert limiter.acquire() is True
    assert limiter.acquire() is False

    multi = MultiBucketRateLimiter(RateLimitConfig(rate_per_second=1.0, capacity=1))
    assert multi.categories() == []
    assert multi.acquire("new-category") is True
    assert multi.categories() == ["new-category"]
    multi.reduce_rate("new-category", 0.0)
    assert multi.get_bucket("new-category").rate == 0.0


def test_retry_does_not_retry_writes_and_requires_sender() -> None:
    calls: list[int] = []

    def send(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(1)
        return 503, {}

    client = RetryableHttpClient(
        RetryConfig(max_attempts=3, base_delay=0.0, max_delay=0.0, jitter=0.0),
        send=send,
    )
    assert client.request("POST", "/orders") == (503, {})
    assert calls == [1]
    with pytest.raises(TypeError):
        RetryableHttpClient(RetryConfig()).request("GET", "/orders")


def test_circuit_breaker_requires_sender_and_fails_fast_after_open() -> None:
    with pytest.raises(TypeError):
        CircuitBreaker(CircuitBreakerConfig()).request("GET", "/health")

    breaker = CircuitBreaker(
        CircuitBreakerConfig(failure_threshold=1, cooldown_seconds=60.0),
        send=lambda method, url, **kwargs: (500, {}),
    )
    breaker.request("GET", "/health")
    with pytest.raises(CircuitBreakerOpenError):
        breaker.request("GET", "/health")


def test_transport_propagates_token_provider_failure() -> None:
    def failed_provider() -> str:
        raise RuntimeError("token unavailable")

    transport = HttpTransport(
        fetch=lambda method, url, **kwargs: (200, {}),
        token_provider=failed_provider,
    )
    with pytest.raises(RuntimeError, match="token unavailable"):
        transport.get("/orders")


def test_token_scheduler_counts_refresh_errors() -> None:
    class _FailingManager:
        def ensure_token(self, **kwargs: object) -> str:
            raise RuntimeError("refresh failed")

    scheduler = TokenRefreshScheduler(_FailingManager(), interval_seconds=3600.0)
    assert scheduler.refresh_now() is False
    assert scheduler.error_count() == 1
    assert scheduler.refresh_count() == 0
    scheduler.stop()


def test_durable_token_manager_recovers_from_corrupt_state(tmp_path: Path) -> None:
    path = tmp_path / "token.json"
    path.write_text("not-json")
    manager = DurableTokenManager(path)

    assert manager.current() == ""
    assert manager.ensure_token() == "gen-1"
    assert manager.current() == "gen-1"


def test_durable_token_manager_does_not_reset_generation_after_corruption(
    tmp_path: Path,
) -> None:
    path = tmp_path / "token.json"
    manager = DurableTokenManager(path)

    assert manager.ensure_token() == "gen-1"
    assert manager.ensure_token(force_refresh=True) == "gen-2"
    path.write_text("not-json")

    assert manager.ensure_token(force_refresh=True) == "gen-3"
    assert json.loads(path.read_text())["generation"] == 3
    path.unlink()
    assert manager.ensure_token(force_refresh=True) == "gen-4"
    assert json.loads(path.read_text())["generation"] == 4


# ---------------------------------------------------------------------------
# Datalake and serialization empty/error surfaces
# ---------------------------------------------------------------------------


def test_datalake_empty_catalog_and_mcp_tools(tmp_path: Path) -> None:
    catalog = DataCatalog(tmp_path)
    assert catalog.list_tables() == []
    assert catalog.get_schema() == ["timestamp", "open", "high", "low", "close", "volume"]
    assert catalog.read_bars("MISSING") == []
    assert catalog.query_bars("MISSING") == []

    server = DatalakeMcpServer(catalog)
    assert server.call_tool("list_tables", {}) == []
    assert server.call_tool("get_schema", {}) == catalog.get_schema()
    assert server.call_tool("sync_status", {"symbol": "MISSING"}) == {"has_bars": False}


class _Color(Enum):
    RED = "red"


@dataclass(frozen=True, slots=True)
class _SerializableEdge(Serializable):
    prices: tuple[Price, ...]
    color: _Color
    metadata: dict[str, int]
    uid: UUID
    day: date


def test_serialization_handles_variadic_tuple_and_nested_types() -> None:
    value = _SerializableEdge(
        prices=(Price(value=Decimal("1")), Price(value=Decimal("2"))),
        color=_Color.RED,
        metadata={"count": 2},
        uid=UUID("12345678-1234-5678-1234-567812345678"),
        day=date(2026, 8, 1),
    )

    assert _SerializableEdge.from_dict(value.to_dict()) == value
