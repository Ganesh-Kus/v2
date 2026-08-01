"""HistoricalSeries contract tests (F3, D-5): conversions + time-series ops.

Closes the top coverage gap from ``v3/docs/coverage-report.md``
(``domain/market.py`` was 47% lines / 65 missing). Covers the lazy-import
conversions (to_dataframe/to_polars/to_arrow guard + happy path via stub
modules), resample/_bucketize, slice, window, rolling/_aggregate,
indicator/_sma, indicators chaining, and stream().
"""

from __future__ import annotations

import builtins
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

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


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _candle(i: int, *, base: datetime) -> Candle:
    close = Decimal(10 + i)
    return Candle(
        instrument=_eq(),
        timeframe=Timeframe.M1,
        ohlc=OHLC(
            open=Price(value=close - Decimal(1)),
            high=Price(value=close + Decimal(2)),
            low=Price(value=close - Decimal(3)),
            close=Price(value=close),
        ),
        volume=Quantity(value=Decimal(100 * (i + 1))),
        timestamp=base + timedelta(minutes=i),
    )


def _series(n: int = 5, *, base: datetime | None = None) -> HistoricalSeries:
    start = base or datetime(2026, 7, 31, 9, 0, tzinfo=UTC)
    candles = [_candle(i, base=start) for i in range(n)]
    return HistoricalSeries(
        instrument=_eq(),
        timeframe=Timeframe.M1,
        candles=candles,
        start=candles[0].timestamp,
        end=candles[-1].timestamp,
    )


# ---------------------------------------------------------------------------
# Lazy-import conversions: guard branch (module missing) + stub happy path
# ---------------------------------------------------------------------------


def _force_missing(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Make ``import <name>`` raise ImportError regardless of the environment."""
    monkeypatch.delitem(sys.modules, name, raising=False)
    real_import = builtins.__import__

    def fake_import(mod: str, *args: object, **kwargs: object) -> object:
        if mod == name:
            raise ImportError(f"No module named {name!r}")
        return real_import(mod, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


class _Frame:
    def __init__(self, payload: object) -> None:
        self.payload = payload


class _PandasStub:
    def DataFrame(self, rows: list[dict[str, object]]) -> _Frame:
        return _Frame(rows)


class _PolarsStub:
    def DataFrame(self, data: dict[str, object]) -> _Frame:
        return _Frame(data)


class _ArrowTable:
    @staticmethod
    def from_pydict(data: dict[str, object]) -> _Frame:
        return _Frame(data)


class _PyArrowStub:
    Table = _ArrowTable


def _columns(frame: _Frame) -> set[str]:
    return set(frame.payload[0].keys()) if frame.payload else set()


def test_to_dataframe_guard_raises_without_pandas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _force_missing(monkeypatch, "pandas")
    with pytest.raises(CapabilityNotSupportedError):
        _series().to_dataframe()


def test_to_dataframe_happy_path_with_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pandas", _PandasStub())
    frame = _series().to_dataframe()
    assert isinstance(frame, _Frame)
    assert _columns(frame) == {"timestamp", "open", "high", "low", "close", "volume"}
    assert frame.payload[0]["close"] == Decimal(10)


def test_to_polars_guard_raises_without_polars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _force_missing(monkeypatch, "polars")
    with pytest.raises(CapabilityNotSupportedError):
        _series().to_polars()


def test_to_polars_happy_path_with_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "polars", _PolarsStub())
    frame = _series().to_polars()
    assert isinstance(frame, _Frame)
    assert "close" in frame.payload
    assert len(frame.payload["close"]) == 5


def test_to_arrow_guard_raises_without_pyarrow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _force_missing(monkeypatch, "pyarrow")
    with pytest.raises(CapabilityNotSupportedError):
        _series().to_arrow()


def test_to_arrow_happy_path_with_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pyarrow", _PyArrowStub())
    frame = _series().to_arrow()
    assert isinstance(frame, _Frame)
    assert len(frame.payload["close"]) == 5


# ---------------------------------------------------------------------------
# resample / _bucketize
# ---------------------------------------------------------------------------


def test_resample_m1_to_m5_aggregates() -> None:
    series = _series(5)  # 09:00..09:04 M1
    resampled = series.resample(Timeframe.M5)
    assert len(resampled.candles) == 1
    candle = resampled.candles[0]
    # open = first open, close = last close
    assert candle.ohlc.open.value == 9
    assert candle.ohlc.close.value == 14
    # high/low are Price objects per the OHLC contract (not raw Decimals)
    assert isinstance(candle.ohlc.high, Price)
    assert isinstance(candle.ohlc.low, Price)
    assert candle.ohlc.high.value == 16  # max of (12..16)
    assert candle.ohlc.low.value == 7  # min of (7..11)
    assert candle.volume.value == Decimal(100 * (1 + 2 + 3 + 4 + 5))


def test_resample_crosses_bucket_boundary() -> None:
    series = _series(6)  # 09:00..09:05 => two M5 buckets
    resampled = series.resample(Timeframe.M5)
    assert len(resampled.candles) == 2
    assert resampled.candles[0].volume.value == Decimal(100 * (1 + 2 + 3 + 4 + 5))
    assert resampled.candles[1].volume.value == Decimal(600)


def test_resample_preserves_timeframe() -> None:
    resampled = _series(5).resample(Timeframe.H1)
    assert resampled.timeframe is Timeframe.H1


# ---------------------------------------------------------------------------
# slice
# ---------------------------------------------------------------------------


def test_slice_filters_inclusive_range() -> None:
    start = datetime(2026, 7, 31, 9, 0, tzinfo=UTC)
    series = _series(5, base=start)
    sliced = series.slice(
        start=start + timedelta(minutes=1),
        end=start + timedelta(minutes=3),
    )
    assert [c.ohlc.close.value for c in sliced.candles] == [11, 12, 13]


def test_slice_empty_when_outside_range() -> None:
    start = datetime(2026, 7, 31, 9, 0, tzinfo=UTC)
    sliced = _series(5, base=start).slice(
        start=start + timedelta(days=1),
        end=start + timedelta(days=2),
    )
    assert sliced.candles == []


# ---------------------------------------------------------------------------
# window
# ---------------------------------------------------------------------------


def test_window_returns_trailing_candles() -> None:
    series = _series(5)
    assert [c.ohlc.close.value for c in series.window(3).candles] == [12, 13, 14]


def test_window_rejects_non_positive() -> None:
    with pytest.raises(ValueError):
        _series().window(0)
    with pytest.raises(ValueError):
        _series().window(-1)


# ---------------------------------------------------------------------------
# rolling / _aggregate
# ---------------------------------------------------------------------------


def test_rolling_trailing_aggregates() -> None:
    series = _series(5)  # closes 10..14, highs 12..16, lows 7..11, vol 100..500
    rolled = series.rolling(2)
    assert len(rolled.candles) == 5
    second = rolled.candles[1]  # chunk = candles[0:2]
    assert second.ohlc.open.value == 9  # first open
    assert second.ohlc.close.value == 11  # last close
    assert isinstance(second.ohlc.high, Price)
    assert isinstance(second.ohlc.low, Price)
    assert second.ohlc.high.value == 13  # max(12, 13)
    assert second.ohlc.low.value == 7  # min(7, 8)
    assert second.volume.value == Decimal(100 + 200)
    # single-candle chunk mirrors the input candle
    first = rolled.candles[0]
    assert first.ohlc.open.value == 9
    assert first.ohlc.close.value == 10
    assert first.ohlc.high.value == 12
    assert first.ohlc.low.value == 7
    assert first.volume.value == Decimal(100)


def test_rolling_rejects_non_positive() -> None:
    with pytest.raises(ValueError):
        _series().rolling(0)
    with pytest.raises(ValueError):
        _series().rolling(-2)


# ---------------------------------------------------------------------------
# indicator / _sma + indicators chaining
# ---------------------------------------------------------------------------


def test_indicator_sma_values() -> None:
    series = _series(5)  # closes 10,11,12,13,14
    sma = series.indicator("sma", period=2)
    assert [c.ohlc.close.value for c in sma.candles] == [
        Decimal("10"),
        Decimal("10.5"),
        Decimal("11.5"),
        Decimal("12.5"),
        Decimal("13.5"),
    ]


def test_indicator_case_insensitive() -> None:
    sma = _series(5).indicator("SMA", period=2)
    assert sma.candles[1].ohlc.close.value == Decimal("10.5")


def test_indicator_unknown_raises() -> None:
    with pytest.raises(CapabilityNotSupportedError):
        _series().indicator("bogus")


def test_indicators_chains() -> None:
    # Two SMA passes: closes 10..14 -> 10, 10.5, 11.5, 12.5, 13.5 -> 13.0.
    sma = _series(5).indicators(["sma", "sma"], period=2)
    assert sma.candles[-1].ohlc.close.value == Decimal("13.0")


# ---------------------------------------------------------------------------
# stream
# ---------------------------------------------------------------------------


def test_stream_raises_without_session() -> None:
    with pytest.raises(CapabilityNotSupportedError):
        _series().stream()
