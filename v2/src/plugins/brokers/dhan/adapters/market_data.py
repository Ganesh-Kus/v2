"""Dhan market data — quote / ltp / depth / history."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from domain.entities import Bar, MarketDepth, Quote
from domain.value_objects import InstrumentId, Price, Quantity, TimeFrame
from plugins.brokers.common.market_data import BaseMarketDataAdapter, build_bar, parse_datetime, parse_decimal
from plugins.brokers.dhan.wire import DhanWire

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport

logger = logging.getLogger(__name__)

# Dhan intraday session times by exchange.
_SESSION_OPEN = {"MCX": "09:00:00", "MCX_COMM": "09:00:00"}
_SESSION_CLOSE = {"MCX": "23:30:00", "MCX_COMM": "23:30:00"}
_DEFAULT_OPEN = "09:15:00"
_DEFAULT_CLOSE = "15:30:00"

# Map TimeFrame values to Dhan intraday interval strings.
_INTRADAY_INTERVALS = {
    "1": "1", "1M": "1", "1m": "1",
    "5": "5", "5M": "5", "5m": "5",
    "15": "15", "15M": "15", "15m": "15",
    "25": "25",
    "60": "60", "60M": "60", "60m": "60",
}


class DhanMarketDataAdapter(BaseMarketDataAdapter[DhanWire]):
    """Dhan market data adapter using shared base patterns."""

    # Dhan uses POST for all market data endpoints
    _QUOTE_ENDPOINT = "/marketfeed/quote"
    _LTP_ENDPOINT = "/marketfeed/ltp"

    def __init__(self, transport, wire: DhanWire) -> None:
        super().__init__(transport, wire)

    # --- Instrument key/segment (delegate to wire) ---

    def _get_instrument_key(self, instrument_id: InstrumentId) -> str:
        return self._wire.security_id(instrument_id)

    def _get_segment(self, instrument_id: InstrumentId) -> str:
        return self._wire.get_segment(instrument_id)

    def _get_instrument_type(self, instrument_id: InstrumentId) -> str:
        return self._wire.get_instrument_type(instrument_id)

    # --- Endpoint overrides (Dhan uses POST with JSON body) ---
    #
    # These build the request payload straight from InstrumentId via the wire
    # adapter (get_segment/get_instrument_type) instead of guessing the
    # segment from the bare numeric security_id — that guess broke for
    # options (security_id ranges aren't ordered by segment; e.g. an NFO
    # option can have a lower id than an NSE equity), causing Dhan to 400
    # with DH-905 on the wrong exchangeSegment/instrument combination.

    def _get_quote_endpoint(self, instrument_id: InstrumentId) -> tuple[str, dict[str, Any]]:
        segment = self._wire.get_segment(instrument_id)
        sec = self._wire.security_id(instrument_id)
        return self._QUOTE_ENDPOINT, {segment: [int(sec)]}

    def _get_ltp_endpoint(self, instrument_id: InstrumentId) -> tuple[str, dict[str, Any]]:
        segment = self._wire.get_segment(instrument_id)
        sec = self._wire.security_id(instrument_id)
        return self._LTP_ENDPOINT, {segment: [int(sec)]}

    def _get_depth_endpoint(self, instrument_id: InstrumentId) -> tuple[str, dict[str, Any]]:
        # Dhan returns depth in the quote response — same endpoint.
        segment = self._wire.get_segment(instrument_id)
        sec = self._wire.security_id(instrument_id)
        return self._QUOTE_ENDPOINT, {segment: [int(sec)]}

    def _get_history_endpoint(
        self,
        instrument_id: InstrumentId,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
    ) -> tuple[str, dict[str, Any]]:
        interval = timeframe.value if hasattr(timeframe, "value") else str(timeframe)
        segment = self._wire.get_segment(instrument_id)
        instrument_type = self._wire.get_instrument_type(instrument_id)
        sec = self._wire.security_id(instrument_id)

        if interval in _INTRADAY_INTERVALS:
            # Intraday: use /charts/intraday with session times
            exchange = instrument_id.exchange
            sess_open = _SESSION_OPEN.get(exchange.upper(), _DEFAULT_OPEN)
            sess_close = _SESSION_CLOSE.get(exchange.upper(), _DEFAULT_CLOSE)
            from_date = start.strftime("%Y-%m-%d")
            to_date = end.strftime("%Y-%m-%d")
            return (
                "/charts/intraday",
                {
                    "securityId": sec,
                    "exchangeSegment": segment,
                    "instrument": instrument_type,
                    "interval": _INTRADAY_INTERVALS[interval],
                    "oi": True,
                    "fromDate": f"{from_date} {sess_open}",
                    "toDate": f"{to_date} {sess_close}",
                },
            )
        else:
            # Daily: use /charts/historical
            from_date = start.strftime("%Y-%m-%d")
            to_date = end.strftime("%Y-%m-%d")
            return (
                "/charts/historical",
                {
                    "securityId": sec,
                    "exchangeSegment": segment,
                    "instrument": instrument_type,
                    "expiryCode": 0,
                    "oi": True,
                    "fromDate": from_date,
                    "toDate": to_date,
                },
            )

    # --- Override get methods to use POST (Dhan uses POST for all market data) ---

    def get_quote(self, instrument_id: InstrumentId) -> Quote:
        path, payload = self._get_quote_endpoint(instrument_id)
        native = self._transport.post(path, json=payload)
        return self._wire.to_quote(native, instrument_id=instrument_id)

    def get_ltp(self, instrument_id: InstrumentId) -> Price:
        path, payload = self._get_ltp_endpoint(instrument_id)
        native = self._transport.post(path, json=payload)
        return self._wire.to_ltp(native, instrument_id=instrument_id)

    def get_depth(self, instrument_id: InstrumentId) -> MarketDepth:
        path, payload = self._get_depth_endpoint(instrument_id)
        native = self._transport.post(path, json=payload)
        return self._wire.to_depth(native, instrument_id=instrument_id)

    def get_history(
        self,
        instrument_id: InstrumentId,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
    ) -> list[Bar]:
        path, payload = self._get_history_endpoint(instrument_id, timeframe, start, end)
        native = self._transport.post(path, json=payload)
        return self._parse_history_response(native, instrument_id, timeframe, start)

    def _parse_history_response(
        self,
        native: Any,
        instrument_id: InstrumentId,
        timeframe: TimeFrame,
        start: datetime,
    ) -> list[Bar]:
        # Dhan returns either:
        #  - columnar dict: {"open":[...],"high":[...],"timestamp":[...]}  (both daily & intraday)
        #  - list of row dicts (some callers)
        candles = native if isinstance(native, list) else native.get("data", native)
        if isinstance(candles, dict) and "open" in candles:
            # Columnar format — transpose to rows aligned by index.
            n = len(candles.get("open", []))
            rows = []
            for i in range(n):
                rows.append(
                    {
                        "timestamp": candles.get("timestamp", [None] * n)[i],
                        "open": candles.get("open", [0] * n)[i],
                        "high": candles.get("high", [0] * n)[i],
                        "low": candles.get("low", [0] * n)[i],
                        "close": candles.get("close", [0] * n)[i],
                        "volume": candles.get("volume", [0] * n)[i],
                    }
                )
        elif isinstance(candles, dict):
            rows = candles.get("data", [])
        else:
            rows = candles

        bars: list[Bar] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            ts = start
            if "timestamp" in row and row["timestamp"] is not None:
                try:
                    ts = datetime.fromtimestamp(int(row["timestamp"]), tz=UTC)
                except (ValueError, TypeError, OSError):
                    try:
                        ts = datetime.fromisoformat(str(row["timestamp"]))
                    except (ValueError, TypeError):
                        pass
            bars.append(
                Bar(
                    instrument_id=instrument_id,
                    open=Price(value=parse_decimal(row.get("open", 0))),
                    high=Price(value=parse_decimal(row.get("high", 0))),
                    low=Price(value=parse_decimal(row.get("low", 0))),
                    close=Price(value=parse_decimal(row.get("close", 0))),
                    volume=Quantity(value=parse_decimal(row.get("volume", 0))),
                    timeframe=timeframe,
                    timestamp=ts,
                )
            )
        return bars

    # --- Batch operations (Dhan supports native batch) ---

    def get_batch_ltp(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Price]:
        """Native batch LTP — single HTTP call for multiple symbols."""
        segment_map: dict[str, list[int]] = {}
        id_map: dict[str, InstrumentId] = {}
        for iid in instrument_ids:
            try:
                sec = self._wire.security_id(iid)
                segment = self._wire.get_segment(iid)
                segment_map.setdefault(segment, []).append(int(sec))
                id_map[sec] = iid
            except (KeyError, ValueError):
                continue
        if not segment_map:
            return {}
        native = self._transport.post("/marketfeed/ltp", json=segment_map)
        result: dict[InstrumentId, Price] = {}
        for _seg, sids in native.get("data", {}).items():
            for sid_str, info in sids.items():
                iid = id_map.get(sid_str)
                if iid:
                    result[iid] = Price(value=parse_decimal(info.get("last_price", 0)))
        return result

    def get_batch_quote(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Quote]:
        """Native batch quote — single HTTP call for multiple symbols."""
        segment_map: dict[str, list[int]] = {}
        id_map: dict[str, InstrumentId] = {}
        for iid in instrument_ids:
            try:
                sec = self._wire.security_id(iid)
                segment = self._wire.get_segment(iid)
                segment_map.setdefault(segment, []).append(int(sec))
                id_map[sec] = iid
            except (KeyError, ValueError):
                continue
        if not segment_map:
            return {}
        native = self._transport.post("/marketfeed/quote", json=segment_map)
        result: dict[InstrumentId, Quote] = {}
        for _seg, sids in native.get("data", {}).items():
            for sid_str, info in sids.items():
                iid = id_map.get(sid_str)
                if iid:
                    result[iid] = self._wire.to_quote(info, instrument_id=iid)
        return result