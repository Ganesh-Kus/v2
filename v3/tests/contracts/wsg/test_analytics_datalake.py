"""WS-G contract tests: analytics suite (F15) + datalake (F16/F28).

Clean-room reimplementation of the legacy `src/application/analytics/suite/*`
and `src/datalake/*` surfaces — same features, FDS object model, zero code copy.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from tradex_v3.analytics import (
    advance_decline,
    basis,
    black_scholes_call,
    ema,
    imbalance,
    intrinsic_call,
    max_drawdown,
    pe_ratio,
    poc,
    rank_by_return,
    realized_vol,
    rsi,
    sector_strength,
    sharpe,
    sma,
    split_windows,
    win_rate,
)
from tradex_v3.analytics.engine import AnalyticsEngine
from tradex_v3.datalake.catalog import DataCatalog
from tradex_v3.datalake.corporate_actions import CorporateActionStore
from tradex_v3.datalake.mcp_server import DatalakeMcpServer
from tradex_v3.datalake.quality import DataQualityEngine
from tradex_v3.datalake.source_selection import DataSourceKind, SourceSelectionPolicy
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

# ---------------------------------------------------------------------------
# Analytics suite — indicators (F15)
# ---------------------------------------------------------------------------


def test_sma_returns_trailing_averages() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert sma(values, 3) == [2.0, 3.0, 4.0]


def test_sma_rejects_bad_period() -> None:
    assert sma([1.0, 2.0], 5) == []
    assert sma([1.0], 0) == []


def test_ema_is_exponentially_weighted() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    out = ema(values, 3)
    assert len(out) == 3
    assert out[0] == pytest.approx(2.0)  # seed = mean of first 3
    assert out[-1] < 5.0


def test_rsi_wilder() -> None:
    # Monotonic uptrend => RSI should be 100.
    values = [float(i) for i in range(1, 20)]
    out = rsi(values, 14)
    assert len(out) == 5
    assert out[-1] == pytest.approx(100.0)


def test_realized_vol() -> None:
    # Flat prices => zero vol.
    flat = [100.0] * 10
    assert realized_vol(flat) == 0.0
    # Rising prices => positive vol.
    assert realized_vol([100.0 * (1.01**i) for i in range(20)]) > 0.0


def test_options_and_futures_helpers() -> None:
    assert intrinsic_call(spot=105.0, strike=100.0) == pytest.approx(5.0)
    assert intrinsic_call(spot=95.0, strike=100.0) == 0.0
    assert black_scholes_call(spot=100.0, strike=100.0, time_years=1.0, rate=0.0, sigma=0.2) > 0.0
    assert basis(105.0, 100.0) == pytest.approx(5.0)


def test_fundamentals_pe_ratio() -> None:
    assert pe_ratio(price=100.0, eps=10.0) == pytest.approx(10.0)
    with pytest.raises(ValueError):
        pe_ratio(price=100.0, eps=0.0)


def test_breadth_volume_orderflow() -> None:
    assert advance_decline([1.0, -1.0, 0.5, 0.0]) == (2, 1, 2.0)
    assert imbalance(bid_size=30.0, ask_size=10.0) == pytest.approx(0.5)
    assert imbalance(0.0, 0.0) == 0.0


def test_probability_and_sector() -> None:
    assert win_rate([1.0, -1.0, 2.0]) == pytest.approx(2 / 3)
    assert win_rate([]) == 0.0
    assert sector_strength({"A": 0.1, "B": 0.5}) == [("B", 0.5), ("A", 0.1)]


def test_volume_profile_poc() -> None:
    assert poc({100.0: 10, 101.0: 50, 102.0: 20}) == 101.0
    assert poc({}) is None


def test_walk_forward_split_windows() -> None:
    windows = split_windows(n=100, train=40, test=20)
    assert windows == [(0, 40, 40, 60), (20, 60, 60, 80), (40, 80, 80, 100)]


def test_reports_sharpe_and_drawdown() -> None:
    assert sharpe([1.0] * 5) == 0.0
    assert max_drawdown([100.0, 90.0, 95.0, 70.0]) == pytest.approx(0.30)
    assert max_drawdown([]) == 0.0


def test_ranking() -> None:
    assert rank_by_return({"A": 0.1, "B": 0.5, "C": 0.2}) == ["B", "C", "A"]


# ---------------------------------------------------------------------------
# AnalyticsEngine (D-15) — indicator/report over HistoricalSeries
# ---------------------------------------------------------------------------


def _series() -> HistoricalSeries:
    eq = Equity.of("NSE", "RELIANCE")
    candles = []
    for i, close in enumerate([100.0, 101.0, 102.0, 103.0, 104.0], start=1):
        candles.append(
            Candle(
                instrument=eq,
                timeframe=Timeframe.D1,
                ohlc=OHLC(
                    open=Price(value=Decimal(str(close - 1))),
                    high=Price(value=Decimal(str(close + 1))),
                    low=Price(value=Decimal(str(close - 1))),
                    close=Price(value=Decimal(str(close))),
                ),
                volume=Quantity(value=Decimal("1000")),
                timestamp=datetime(2026, 7, i, 10, 0, tzinfo=UTC),
            )
        )
    return HistoricalSeries(
        instrument=eq,
        timeframe=Timeframe.D1,
        candles=candles,
        start=candles[0].timestamp,
        end=candles[-1].timestamp,
    )


def test_analytics_engine_indicator_returns_series() -> None:
    engine = AnalyticsEngine()
    out = engine.indicator(_series(), "sma", period=3)
    assert isinstance(out, HistoricalSeries)
    # sma(3) over 5 candles => 3 output candles (trailing window).
    assert len(out.candles) == 3


def test_analytics_engine_report_returns_dict() -> None:
    engine = AnalyticsEngine()
    report = engine.report("max_drawdown", _series())
    assert isinstance(report, dict)
    assert "max_drawdown" in report


# ---------------------------------------------------------------------------
# Datalake — catalog, quality, source selection, corporate actions, MCP (F16/F28)
# ---------------------------------------------------------------------------


def test_data_catalog_round_trip(tmp_path: Path) -> None:
    catalog = DataCatalog(tmp_path)
    bar = {
        "timestamp": "2026-07-01T10:00:00+00:00",
        "open": "100.0",
        "high": "105.0",
        "low": "99.0",
        "close": "104.0",
        "volume": "1000",
    }
    catalog.write_bars("RELIANCE", [bar])
    rows = catalog.read_bars(
        "RELIANCE",
        start=datetime(2026, 7, 1, 9, 0, tzinfo=UTC),
        end=datetime(2026, 7, 1, 11, 0, tzinfo=UTC),
    )
    assert len(rows) == 1
    assert catalog.has_bars("RELIANCE")
    assert not catalog.has_bars("NOPE")


def test_quality_engine_detect_gaps() -> None:
    engine = DataQualityEngine()
    ts = [
        datetime(2026, 7, 1, 10, 0, tzinfo=UTC),
        datetime(2026, 7, 1, 10, 5, tzinfo=UTC),
        datetime(2026, 7, 1, 10, 30, tzinfo=UTC),  # gap of 25m
    ]
    gaps = engine.detect_gaps(ts, expected_delta=timedelta(minutes=5))
    assert gaps == [
        (datetime(2026, 7, 1, 10, 5, tzinfo=UTC), datetime(2026, 7, 1, 10, 30, tzinfo=UTC))
    ]


def test_source_selection_prefers_datalake(tmp_path: Path) -> None:
    catalog = DataCatalog(tmp_path)
    catalog.write_bars("NSE:RELIANCE", [{"timestamp": "2026-07-01T10:00:00+00:00", "close": "100"}])
    policy = SourceSelectionPolicy(catalog)
    iid = InstrumentId.parse("NSE:RELIANCE")
    assert policy.select(iid, Timeframe.D1) is DataSourceKind.DATALAKE
    missing = InstrumentId.parse("NSE:TCS")
    assert policy.select(missing, Timeframe.D1) is DataSourceKind.BROKER_HISTORICAL


def test_corporate_actions_split_adjustment() -> None:
    store = CorporateActionStore()
    store.record_split("RELIANCE", 2.0)
    assert store.adjust_price(2000.0, symbol="RELIANCE") == pytest.approx(1000.0)
    assert store.adjust_price(2000.0, ratio=4.0) == pytest.approx(500.0)
    with pytest.raises(KeyError):
        store.adjust_price(100.0, symbol="UNKNOWN")
    with pytest.raises(ValueError):
        store.record_split("RELIANCE", 0.0)


def test_datalake_mcp_server(tmp_path: Path) -> None:
    catalog = DataCatalog(tmp_path)
    catalog.write_bars("RELIANCE", [{"timestamp": "2026-07-01T10:00:00+00:00", "close": "100"}])
    server = DatalakeMcpServer(catalog)
    tools = {t["name"] for t in server.list_tools()}
    assert {"query_bars", "sync_status"} <= tools
    rows = server.call_tool(
        "query_bars",
        {"symbol": "RELIANCE", "start": "2026-07-01T09:00:00Z", "end": "2026-07-01T11:00:00Z"},
    )
    assert len(rows) == 1
    status = server.call_tool("sync_status", {"symbol": "RELIANCE"})
    assert status["has_bars"] is True
    with pytest.raises(ValueError):
        server.call_tool("nope", {})
