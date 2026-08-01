"""AnalyticsEngine (D-15): indicator/report evaluation over HistoricalSeries.

The engine is a WS-G implementation of the protocol WS-B's ``AnalyticsService``
delegates to. Indicator output replaces the close of the trailing
``len(values)`` candles of the input series (D-15).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from tradex_v3.analytics.breadth import advance_decline
from tradex_v3.analytics.indicators import ema, rsi, sma
from tradex_v3.analytics.probability import win_rate
from tradex_v3.analytics.reports import max_drawdown, sharpe
from tradex_v3.analytics.volatility import realized_vol
from tradex_v3.domain.errors import CapabilityNotSupportedError
from tradex_v3.domain.market import Candle, HistoricalSeries
from tradex_v3.domain.value_objects import Price


class AnalyticsEngine:
    """Pure, session-independent analytics over ``HistoricalSeries``."""

    _INDICATORS = {"sma": sma, "ema": ema, "rsi": rsi}
    _DEFAULTS = {"sma": 20, "ema": 20, "rsi": 14}

    def indicator(
        self,
        series: HistoricalSeries,
        name: str,
        **params: Any,
    ) -> HistoricalSeries:
        key = name.lower()
        func = self._INDICATORS.get(key)
        if func is None:
            raise CapabilityNotSupportedError(f"indicator {name!r} is not implemented")
        period = int(params.get("period", self._DEFAULTS[key]))
        closes = [float(c.ohlc.close.value) for c in series.candles]
        return self._with_close(series, func(closes, period))

    def indicators(
        self,
        series: HistoricalSeries,
        names: list[str],
        **params: Any,
    ) -> HistoricalSeries:
        result = series
        for name in names:
            result = self.indicator(result, name, **params)
        return result

    def report(self, name: str, series: HistoricalSeries, **params: Any) -> dict[str, Any]:
        closes = [float(c.ohlc.close.value) for c in series.candles]
        key = name.lower()
        if key == "max_drawdown":
            return {"max_drawdown": max_drawdown(closes)}
        if key == "sharpe":
            return {
                "sharpe": sharpe(
                    closes,
                    risk_free=float(params.get("risk_free", 0.0)),
                    periods_per_year=int(params.get("periods_per_year", 252)),
                )
            }
        if key == "realized_vol":
            return {
                "realized_vol": realized_vol(
                    closes,
                    periods_per_year=int(params.get("periods_per_year", 252)),
                )
            }
        if key == "win_rate":
            return {"win_rate": win_rate(closes)}
        if key == "advance_decline":
            adv, dec, ratio = advance_decline(closes)
            return {"advances": adv, "declines": dec, "adv_dec_ratio": ratio}
        raise CapabilityNotSupportedError(f"report {name!r} is not implemented")

    @staticmethod
    def _with_close(series: HistoricalSeries, values: list[float]) -> HistoricalSeries:
        if not values:
            return HistoricalSeries(
                instrument=series.instrument,
                timeframe=series.timeframe,
                candles=[],
                start=series.start,
                end=series.end,
            )
        trailing = series.candles[-len(values) :]
        candles: list[Candle] = []
        for candle, value in zip(trailing, values, strict=True):
            ohlc = candle.ohlc
            candles.append(
                Candle(
                    instrument=candle.instrument,
                    timeframe=candle.timeframe,
                    ohlc=type(ohlc)(
                        open=ohlc.open,
                        high=ohlc.high,
                        low=ohlc.low,
                        close=Price(value=Decimal(str(value))),
                    ),
                    volume=candle.volume,
                    timestamp=candle.timestamp,
                )
            )
        return HistoricalSeries(
            instrument=series.instrument,
            timeframe=series.timeframe,
            candles=candles,
            start=trailing[0].timestamp,
            end=trailing[-1].timestamp,
        )


__all__ = ["AnalyticsEngine"]
