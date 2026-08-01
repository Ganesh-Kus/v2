"""Market data objects (FDS 05 §6.1/§6.2/§6.8, decisions D-4/D-5/D-11).

Renames ratified in D-11: ``MarketDepth`` -> ``Depth``, ``Bar`` -> ``Candle``,
``Quote.instrument_id`` -> ``Quote.instrument``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from tradex_v3.domain.enums import Timeframe
from tradex_v3.domain.errors import CapabilityNotSupportedError
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.serialization import Serializable
from tradex_v3.domain.value_objects import Price, ProviderMetadata, Quantity


@dataclass(frozen=True, slots=True)
class OHLC(Serializable):
    open: Price
    high: Price
    low: Price
    close: Price


@dataclass(frozen=True, slots=True)
class Depth(Serializable):
    instrument: Instrument
    bids: tuple[tuple[Price, Quantity], ...] = ()
    asks: tuple[tuple[Price, Quantity], ...] = ()
    timestamp: datetime | None = None


@dataclass(frozen=True, slots=True)
class Quote(Serializable):
    instrument: Instrument
    ltp: Price
    bid: Price | None = None
    ask: Price | None = None
    volume: int | None = None
    ohlc: OHLC | None = None
    depth: Depth | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now().astimezone())
    exchange: str = ""
    provider: str = ""
    metadata: dict[str, object] | None = None
    provider_metadata: ProviderMetadata | None = None


@dataclass(frozen=True, slots=True)
class Candle(Serializable):
    instrument: Instrument
    timeframe: Timeframe
    ohlc: OHLC
    volume: Quantity
    timestamp: datetime


@dataclass(frozen=True, slots=True)
class HistoricalSeries(Serializable):
    """Canonical time-series return type (FDS 05 §6.2, D-5).

    ``history()`` returns this — never ``list[Candle]`` and never raw pandas.
    Conversion methods are the only escape hatches.
    """

    instrument: Instrument
    timeframe: Timeframe
    candles: list[Candle]
    start: datetime
    end: datetime

    def to_dataframe(self) -> object:
        """Return a pandas DataFrame of the candles (lazy import; fails loudly if absent)."""
        try:
            import pandas as pd  # type: ignore[import-not-found]
        except ImportError as exc:
            raise CapabilityNotSupportedError("to_dataframe requires pandas") from exc
        rows = [
            {
                "timestamp": c.timestamp,
                "open": c.ohlc.open.value,
                "high": c.ohlc.high.value,
                "low": c.ohlc.low.value,
                "close": c.ohlc.close.value,
                "volume": c.volume.value,
            }
            for c in self.candles
        ]
        return pd.DataFrame(rows)

    def to_polars(self) -> object:
        try:
            import polars as pl  # type: ignore[import-not-found]
        except ImportError as exc:
            raise CapabilityNotSupportedError("to_polars requires polars") from exc
        return pl.DataFrame(
            {
                "timestamp": [c.timestamp for c in self.candles],
                "open": [c.ohlc.open.value for c in self.candles],
                "high": [c.ohlc.high.value for c in self.candles],
                "low": [c.ohlc.low.value for c in self.candles],
                "close": [c.ohlc.close.value for c in self.candles],
                "volume": [c.volume.value for c in self.candles],
            }
        )

    def to_arrow(self) -> object:
        try:
            import pyarrow as pa  # type: ignore[import-not-found]
        except ImportError as exc:
            raise CapabilityNotSupportedError("to_arrow requires pyarrow") from exc
        return pa.Table.from_pydict(
            {
                "timestamp": [c.timestamp for c in self.candles],
                "open": [c.ohlc.open.value for c in self.candles],
                "high": [c.ohlc.high.value for c in self.candles],
                "low": [c.ohlc.low.value for c in self.candles],
                "close": [c.ohlc.close.value for c in self.candles],
                "volume": [c.volume.value for c in self.candles],
            }
        )

    def resample(self, timeframe: Timeframe) -> HistoricalSeries:
        from tradex_v3.domain.market import _bucketize

        buckets = _bucketize(self.candles, timeframe)
        candles = [b for b in buckets.values()]
        return HistoricalSeries(
            instrument=self.instrument,
            timeframe=timeframe,
            candles=candles,
            start=self.start,
            end=self.end,
        )

    def slice(self, start: datetime, end: datetime) -> HistoricalSeries:
        candles = [c for c in self.candles if start <= c.timestamp <= end]
        return HistoricalSeries(
            instrument=self.instrument,
            timeframe=self.timeframe,
            candles=candles,
            start=start,
            end=end,
        )

    def window(self, size: int) -> HistoricalSeries:
        if size <= 0:
            raise ValueError("window size must be positive")
        candles = self.candles[-size:]
        return HistoricalSeries(
            instrument=self.instrument,
            timeframe=self.timeframe,
            candles=candles,
            start=candles[0].timestamp if candles else self.start,
            end=candles[-1].timestamp if candles else self.end,
        )

    def rolling(self, window: int) -> HistoricalSeries:
        """Trailing-window aggregates: open=first, high=max, low=min, close=last, volume=sum."""
        if window <= 0:
            raise ValueError("rolling window must be positive")
        out: list[Candle] = []
        for i in range(len(self.candles)):
            chunk = self.candles[max(0, i - window + 1) : i + 1]
            out.append(_aggregate(chunk))
        return HistoricalSeries(
            instrument=self.instrument,
            timeframe=self.timeframe,
            candles=out,
            start=self.start,
            end=self.end,
        )

    def indicator(self, name: str, **params: object) -> HistoricalSeries:
        """Compute a built-in indicator (currently ``sma``) over closes."""
        if name.lower() == "sma":
            period = int(params.get("period", 20))
            values = [c.ohlc.close.value for c in self.candles]
            sma = [_sma(values, i, period) for i in range(len(values))]
            out: list[Candle] = []
            for candle, value in zip(self.candles, sma, strict=True):
                ohlc = candle.ohlc
                out.append(
                    Candle(
                        instrument=candle.instrument,
                        timeframe=candle.timeframe,
                        ohlc=type(ohlc)(
                            open=ohlc.open, high=ohlc.high, low=ohlc.low, close=Price(value=value)
                        ),
                        volume=candle.volume,
                        timestamp=candle.timestamp,
                    )
                )
            return HistoricalSeries(
                instrument=self.instrument,
                timeframe=self.timeframe,
                candles=out,
                start=self.start,
                end=self.end,
            )
        raise CapabilityNotSupportedError(f"indicator {name!r} is not implemented")

    def indicators(self, names: list[str], **params: object) -> HistoricalSeries:
        result = self
        for name in names:
            result = result.indicator(name, **params)
        return result

    def stream(self) -> object:
        """Live continuation of this series; requires an active session (WS-B)."""
        raise CapabilityNotSupportedError(
            "stream() is available once StreamService is bound (WS-B)"
        )


def _sma(values: list[object], index: int, period: int) -> object:
    from decimal import Decimal

    lo = max(0, index - period + 1)
    chunk = [Decimal(str(v)) for v in values[lo : index + 1]]
    return sum(chunk, Decimal(0)) / Decimal(len(chunk))


def _aggregate(chunk: list[Candle]) -> Candle:
    from decimal import Decimal

    first = chunk[0]
    ohlc = first.ohlc
    return Candle(
        instrument=first.instrument,
        timeframe=first.timeframe,
        ohlc=type(ohlc)(
            open=ohlc.open,
            high=Price(value=max(c.ohlc.high.value for c in chunk)),
            low=Price(value=min(c.ohlc.low.value for c in chunk)),
            close=chunk[-1].ohlc.close,
        ),
        volume=Quantity(value=sum((c.volume.value for c in chunk), Decimal(0))),
        timestamp=chunk[-1].timestamp,
    )


def _bucketize(candles: list[Candle], timeframe: Timeframe) -> dict[int, Candle]:
    """Aggregate candles into fixed time buckets for the target timeframe."""
    import calendar
    from decimal import Decimal

    seconds = {
        Timeframe.M1: 60,
        Timeframe.M5: 300,
        Timeframe.M15: 900,
        Timeframe.H1: 3600,
        Timeframe.D1: 86400,
        Timeframe.W1: 604800,
    }[timeframe]
    buckets: dict[int, list[Candle]] = {}
    for candle in candles:
        epoch = calendar.timegm(candle.timestamp.utctimetuple())
        key = (epoch // seconds) * seconds
        buckets.setdefault(key, []).append(candle)
    out: dict[int, Candle] = {}
    for key, chunk in buckets.items():
        first = chunk[0]
        ohlc = first.ohlc
        out[key] = Candle(
            instrument=first.instrument,
            timeframe=timeframe,
            ohlc=type(ohlc)(
                open=ohlc.open,
                high=Price(value=max(c.ohlc.high.value for c in chunk)),
                low=Price(value=min(c.ohlc.low.value for c in chunk)),
                close=chunk[-1].ohlc.close,
            ),
            volume=Quantity(value=sum((c.volume.value for c in chunk), Decimal(0))),
            timestamp=chunk[-1].timestamp,
        )
    return out


__all__ = ["Candle", "Depth", "HistoricalSeries", "OHLC", "Quote"]
