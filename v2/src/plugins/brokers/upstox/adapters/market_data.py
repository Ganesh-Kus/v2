"""Upstox market data adapter."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from domain.entities import Bar, MarketDepth, Quote
from domain.value_objects import InstrumentId, Price, Quantity, TimeFrame
from plugins.brokers.common.market_data import BaseMarketDataAdapter, build_bar, parse_datetime, parse_decimal
from plugins.brokers.upstox.wire import UpstoxWire

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport


class UpstoxMarketDataAdapter(BaseMarketDataAdapter[UpstoxWire]):
    # Upstox /historical-candle only supports this restricted interval set
    # (per live API: UDAPI1020 — "Interval accepts one of
    # (1minute,30minute,day,week,month)"). Anything else 400s at the broker.
    _INTERVAL_MAP = {
        "1": "1minute", "1m": "1minute", "1M": "1minute",
        "30": "30minute", "30m": "30minute", "30M": "30minute",
        "day": "day", "d": "day", "DAY": "day",
        "week": "week", "month": "month",
    }

    def _get_instrument_key(self, instrument_id: InstrumentId) -> str:
        return self._wire.instrument_key(instrument_id)

    def _get_quote_endpoint(self, key: str) -> tuple[str, dict[str, Any]]:
        return "/market-quote/quotes", {"instrument_key": key}

    def _get_ltp_endpoint(self, key: str) -> tuple[str, dict[str, Any]]:
        return "/market-quote/ltp", {"instrument_key": key}

    def _get_depth_endpoint(self, key: str) -> tuple[str, dict[str, Any]]:
        # Upstox depth comes from same quote endpoint
        return "/market-quote/quotes", {"instrument_key": key}

    def _get_history_endpoint(
        self,
        key: str,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
    ) -> tuple[str, dict[str, Any]]:
        interval = self._INTERVAL_MAP.get(timeframe.value)
        if interval is None:
            raise ValueError(
                f"Unsupported Upstox history interval {timeframe.value!r}. "
                f"Supported: {sorted(self._INTERVAL_MAP.values())}"
            )
        # Upstox uses GET with path params: /historical-candle/{key}/{interval}/{end}/{start}
        path = f"/historical-candle/{key}/{interval}/{end.date()}/{start.date()}"
        return path, {}

    def _parse_history_response(
        self,
        native: Any,
        instrument_id: InstrumentId,
        timeframe: TimeFrame,
        start: datetime,
    ) -> list[Bar]:
        rows = native.get("data", {}).get("candles", []) if isinstance(native, dict) else []
        bars: list[Bar] = []
        for row in rows:
            # Upstox candle: [ts, open, high, low, close, volume, oi]
            ts = parse_datetime(row[0]) if row else start
            bars.append(
                build_bar(
                    instrument_id=instrument_id,
                    timeframe=timeframe,
                    timestamp=ts or start,
                    open_=parse_decimal(row[1] if len(row) > 1 else 0),
                    high=parse_decimal(row[2] if len(row) > 2 else 0),
                    low=parse_decimal(row[3] if len(row) > 3 else 0),
                    close=parse_decimal(row[4] if len(row) > 4 else 0),
                    volume=parse_decimal(row[5] if len(row) > 5 else 0),
                )
            )
        return bars