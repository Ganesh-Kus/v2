"""Upstox market data adapter."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

from domain.entities import Bar, Quote
from domain.value_objects import InstrumentId, Price, TimeFrame
from plugins.brokers.common.market_data import (
    BaseMarketDataAdapter,
    build_bar,
    parse_datetime,
    parse_decimal,
)
from plugins.brokers.upstox.wire import UpstoxWire

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport
    from plugins.brokers.upstox.config import UpstoxConfig

# Real Upstox API cap on instrument_key count per multi-key quote/LTP request.
_MAX_KEYS_PER_REQUEST = 500


class UpstoxMarketDataAdapter(BaseMarketDataAdapter[UpstoxWire]):
    # Upstox /historical-candle only supports this restricted interval set
    # (per live API: UDAPI1020 — "Interval accepts one of
    # (1minute,30minute,day,week,month)"). Anything else 400s at the broker.
    _INTERVAL_MAP: ClassVar[dict[str, str]] = {
        "1": "1minute", "1m": "1minute", "1M": "1minute",
        "30": "30minute", "30m": "30minute", "30M": "30minute",
        "day": "day", "d": "day", "DAY": "day",
        "week": "week", "month": "month",
    }

    def __init__(
        self, transport: BaseTransport, wire: UpstoxWire, *, config: UpstoxConfig | None = None
    ) -> None:
        super().__init__(transport, wire)
        if config is None:
            from plugins.brokers.upstox.config import UpstoxConfig as _Config

            config = _Config()
        self._config = config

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

    # --- Batch operations (native multi-key; chunked at the real API's 500-key cap) ---

    def _chunk_keys(self, keys: list[str]) -> list[list[str]]:
        return [
            keys[i : i + _MAX_KEYS_PER_REQUEST] for i in range(0, len(keys), _MAX_KEYS_PER_REQUEST)
        ]

    def _resolve_batch_keys(
        self, instrument_ids: list[InstrumentId]
    ) -> tuple[list[str], dict[str, InstrumentId]]:
        keys: list[str] = []
        key_map: dict[str, InstrumentId] = {}
        for iid in instrument_ids:
            try:
                key = self._wire.instrument_key(iid)
            except (KeyError, ValueError):
                continue
            keys.append(key)
            key_map[key] = iid
        return keys, key_map

    def get_batch_ltp(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Price]:
        """Native multi-key LTP via ``GET /v3/market-quote/ltp`` (chunked at ≤500 keys).

        Response rows are matched back to InstrumentId via each row's own
        ``instrument_token`` field (the exact key requested) — not the
        response dict's outer map key, which is Upstox's own trading symbol
        and isn't reliably reconstructible for options/futures.
        """
        keys, key_map = self._resolve_batch_keys(instrument_ids)
        if not keys:
            return {}
        result: dict[InstrumentId, Price] = {}
        for chunk in self._chunk_keys(keys):
            params = {"instrument_key": ",".join(chunk)}
            native = self._transport.get(f"{self._config.base_v3}/market-quote/ltp", params=params)
            data = native.get("data", {}) if isinstance(native, dict) else {}
            for row in data.values():
                if not isinstance(row, dict):
                    continue
                iid = key_map.get(str(row.get("instrument_token", "")))
                if iid is None:
                    continue
                result[iid] = Price(value=parse_decimal(row.get("last_price", row.get("ltp", 0))))
        return result

    def get_batch_quote(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Quote]:
        """Native multi-key quote via ``GET /market-quote/quotes`` (chunked at ≤500 keys)."""
        keys, key_map = self._resolve_batch_keys(instrument_ids)
        if not keys:
            return {}
        result: dict[InstrumentId, Quote] = {}
        for chunk in self._chunk_keys(keys):
            params = {"instrument_key": ",".join(chunk)}
            native = self._transport.get("/market-quote/quotes", params=params)
            data = native.get("data", {}) if isinstance(native, dict) else {}
            for row in data.values():
                if not isinstance(row, dict):
                    continue
                iid = key_map.get(str(row.get("instrument_token", "")))
                if iid is None:
                    continue
                result[iid] = self._wire.to_quote({"data": row}, instrument_id=iid)
        return result