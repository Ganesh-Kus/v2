"""AnalyticsEngine report/indicator contract tests (F15, D-15).

Closes the coverage gap in ``analytics/engine.py`` (was 59%): all five
``report()`` branches (max_drawdown, sharpe, realized_vol, win_rate,
advance_decline), the unknown-indicator / unknown-report error branches, the
default-period path, and ``indicators()`` multi-name chaining.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from tradex_v3.analytics.engine import AnalyticsEngine
from tradex_v3.domain import (
    OHLC,
    Candle,
    CapabilityNotSupportedError,
    Equity,
    HistoricalSeries,
    Price,
    Quantity,
    Timeframe,
)


def _series(closes: list[float]) -> HistoricalSeries:
    eq = Equity.of("NSE", "RELIANCE")
    candles = [
        Candle(
            instrument=eq,
            timeframe=Timeframe.D1,
            ohlc=OHLC(
                open=Price(value=Decimal(str(c))),
                high=Price(value=Decimal(str(c + 1))),
                low=Price(value=Decimal(str(c - 1))),
                close=Price(value=Decimal(str(c))),
            ),
            volume=Quantity(value=Decimal("1000")),
            timestamp=datetime(2026, 7, 1 + i, 10, 0, tzinfo=UTC),
        )
        for i, c in enumerate(closes)
    ]
    return HistoricalSeries(
        instrument=eq,
        timeframe=Timeframe.D1,
        candles=candles,
        start=candles[0].timestamp,
        end=candles[-1].timestamp,
    )


# ---------------------------------------------------------------------------
# report() — all five branches
# ---------------------------------------------------------------------------


def test_report_max_drawdown() -> None:
    engine = AnalyticsEngine()
    report = engine.report("max_drawdown", _series([100.0, 90.0, 95.0, 70.0]))
    assert report["max_drawdown"] == pytest.approx(0.30)


def test_report_sharpe_flat_is_zero() -> None:
    report = AnalyticsEngine().report("sharpe", _series([100.0] * 5))
    assert report["sharpe"] == 0.0


def test_report_sharpe_rising_is_positive() -> None:
    report = AnalyticsEngine().report("sharpe", _series([100.0, 101.0, 102.0, 103.0, 104.0]))
    assert report["sharpe"] > 0.0


def test_report_sharpe_with_risk_free_and_periods() -> None:
    report = AnalyticsEngine().report(
        "sharpe",
        _series([100.0, 101.0, 102.0, 103.0, 104.0]),
        risk_free=0.02,
        periods_per_year=365,
    )
    assert "sharpe" in report


def test_report_realized_vol_flat_is_zero() -> None:
    report = AnalyticsEngine().report("realized_vol", _series([100.0] * 5))
    assert report["realized_vol"] == 0.0


def test_report_realized_vol_trend_is_positive() -> None:
    closes = [100.0 * (1.01**i) for i in range(10)]
    report = AnalyticsEngine().report("realized_vol", _series(closes))
    assert report["realized_vol"] > 0.0


def test_report_win_rate() -> None:
    report = AnalyticsEngine().report("win_rate", _series([1.0, -1.0, 2.0]))
    assert report["win_rate"] == pytest.approx(2 / 3)


def test_report_advance_decline() -> None:
    report = AnalyticsEngine().report("advance_decline", _series([1.0, -1.0, 0.5, 0.0]))
    assert report["advances"] == 2
    assert report["declines"] == 1
    assert report["adv_dec_ratio"] == pytest.approx(2.0)


def test_report_unknown_raises() -> None:
    with pytest.raises(CapabilityNotSupportedError):
        AnalyticsEngine().report("bogus_report", _series([1.0, 2.0]))


# ---------------------------------------------------------------------------
# indicator() — error branches, defaults, all indicators
# ---------------------------------------------------------------------------


def test_indicator_unknown_raises() -> None:
    with pytest.raises(CapabilityNotSupportedError):
        AnalyticsEngine().indicator(_series([1.0, 2.0]), "bogus")


def test_indicator_ema() -> None:
    out = AnalyticsEngine().indicator(_series([1.0, 2.0, 3.0, 4.0, 5.0]), "ema", period=3)
    assert isinstance(out, HistoricalSeries)
    assert len(out.candles) == 3


def test_indicator_rsi() -> None:
    closes = [float(i) for i in range(1, 20)]
    out = AnalyticsEngine().indicator(_series(closes), "rsi", period=14)
    assert isinstance(out, HistoricalSeries)
    assert out.candles[-1].ohlc.close.value > 0


def test_indicator_default_period() -> None:
    closes = [float(i) for i in range(1, 26)]
    out = AnalyticsEngine().indicator(_series(closes), "sma")
    assert isinstance(out, HistoricalSeries)
    assert len(out.candles) == 6  # 25 closes, sma(20) -> 6 trailing values


# ---------------------------------------------------------------------------
# indicators() — chaining
# ---------------------------------------------------------------------------


def test_indicators_chains_multiple() -> None:
    out = AnalyticsEngine().indicators(_series([1.0, 2.0, 3.0, 4.0, 5.0]), ["sma", "ema"], period=3)
    assert isinstance(out, HistoricalSeries)
    assert out.candles[-1].ohlc.close.value > 0


def test_indicators_with_unknown_name_raises() -> None:
    with pytest.raises(CapabilityNotSupportedError):
        AnalyticsEngine().indicators(_series([1.0, 2.0]), ["sma", "bogus"])
