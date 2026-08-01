"""Base market data adapter with shared patterns across brokers.

Shared patterns extracted from Upstox/Dhan/Paper adapters:
- get_quote / get_ltp / get_depth / get_history / get_batch_ltp / get_batch_quote
- Transport (BaseTransport) + Wire adapter (BaseWireAdapter) dependency injection
- Instrument ID → broker key conversion via wire adapter
- HTTP GET/POST via transport, response parsing via wire adapter
- Domain entity construction (Quote, Price, MarketDepth, Bar)
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from domain.entities import Bar, MarketDepth, Quote
from domain.value_objects import InstrumentId, Price, Quantity, TimeFrame
from plugins.brokers.common.transport import BaseTransport
from plugins.brokers.common.wire import BaseWireAdapter

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport

logger = logging.getLogger(__name__)


class BaseMarketDataAdapter[WireT: BaseWireAdapter](ABC):
    """Base class for broker market data adapters.

    Subclasses must implement:
    - _get_instrument_key: convert InstrumentId to broker-specific key
    - _get_quote_endpoint: endpoint + params for quote
    - _get_ltp_endpoint: endpoint + params for LTP
    - _get_depth_endpoint: endpoint + params for depth (or reuse quote)
    - _get_history_endpoint: endpoint + params for historical candles
    - _parse_history_response: convert native response to list[Bar]

    Optional overrides:
    - get_batch_ltp / get_batch_quote (if broker supports batch)
    """

    def __init__(self, transport: BaseTransport, wire: WireT) -> None:
        self._transport = transport
        self._wire = wire

    # -- Abstract methods (subclass implements) --------------------------------

    @abstractmethod
    def _get_instrument_key(self, instrument_id: InstrumentId) -> str:
        """Convert InstrumentId to broker-specific instrument key."""
        ...

    @abstractmethod
    def _get_quote_endpoint(self, key: str) -> tuple[str, dict[str, Any]]:
        """Return (endpoint_path, params) for quote request."""
        ...

    @abstractmethod
    def _get_ltp_endpoint(self, key: str) -> tuple[str, dict[str, Any]]:
        """Return (endpoint_path, params) for LTP request."""
        ...

    @abstractmethod
    def _get_depth_endpoint(self, key: str) -> tuple[str, dict[str, Any]]:
        """Return (endpoint_path, params) for depth request."""
        ...

    @abstractmethod
    def _get_history_endpoint(
        self,
        key: str,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
    ) -> tuple[str, dict[str, Any]]:
        """Return (endpoint_path, params) for history request."""
        ...

    @abstractmethod
    def _parse_history_response(
        self,
        native: Any,
        instrument_id: InstrumentId,
        timeframe: TimeFrame,
        start: datetime,
    ) -> list[Bar]:
        """Parse broker-native history response to domain Bar list."""
        ...

    # -- Concrete shared methods (subclass can override) -----------------------

    def get_quote(self, instrument_id: InstrumentId) -> Quote:
        key = self._get_instrument_key(instrument_id)
        path, params = self._get_quote_endpoint(key)
        native = self._transport.get(path, params=params)
        return self._wire.to_quote(native, instrument_id=instrument_id)

    def get_ltp(self, instrument_id: InstrumentId) -> Price:
        key = self._get_instrument_key(instrument_id)
        path, params = self._get_ltp_endpoint(key)
        native = self._transport.get(path, params=params)
        return self._wire.to_ltp(native, instrument_id=instrument_id)

    def get_depth(self, instrument_id: InstrumentId) -> MarketDepth:
        key = self._get_instrument_key(instrument_id)
        path, params = self._get_depth_endpoint(key)
        native = self._transport.get(path, params=params)
        return self._wire.to_depth(native, instrument_id=instrument_id)

    def get_history(
        self,
        instrument_id: InstrumentId,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
    ) -> list[Bar]:
        key = self._get_instrument_key(instrument_id)
        path, params = self._get_history_endpoint(key, timeframe, start, end)
        native = self._transport.get(path, params=params)
        return self._parse_history_response(native, instrument_id, timeframe, start)

    # -- Optional batch methods (override if broker supports) ------------------

    def get_batch_ltp(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Price]:
        """Batch LTP — override if broker supports native batch endpoint."""
        result: dict[InstrumentId, Price] = {}
        for iid in instrument_ids:
            try:
                result[iid] = self.get_ltp(iid)
            except Exception as exc:  # noqa: BLE001 — skip failed instruments in batch
                logger.debug("batch_ltp_skip: %s (%s)", iid, exc)
        return result

    def get_batch_quote(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Quote]:
        """Batch quote — override if broker supports native batch endpoint."""
        result: dict[InstrumentId, Quote] = {}
        for iid in instrument_ids:
            try:
                result[iid] = self.get_quote(iid)
            except Exception as exc:  # noqa: BLE001 — skip failed instruments in batch
                logger.debug("batch_quote_skip: %s (%s)", iid, exc)
        return result


# -- Shared parsing helpers ----------------------------------------------------


def parse_decimal(value: Any, default: str = "0") -> Decimal:
    """Safely parse any value to Decimal."""
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (ValueError, TypeError, InvalidOperation):
        return Decimal(default)


def parse_datetime(value: Any) -> datetime | None:
    """Safely parse datetime from ISO string or timestamp."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        # Handle ISO strings with Z suffix
        s = str(value).replace("Z", "+00:00")
        return datetime.fromisoformat(s)
    except (ValueError, TypeError):
        try:
            # Try unix timestamp
            return datetime.fromtimestamp(int(value), tz=UTC)
        except (ValueError, TypeError, OSError):
            return None


def build_bar(
    instrument_id: InstrumentId,
    timeframe: TimeFrame,
    timestamp: datetime,
    open_: Decimal,
    high: Decimal,
    low: Decimal,
    close: Decimal,
    volume: Decimal,
) -> Bar:
    """Construct a domain Bar with validated decimals."""
    return Bar(
        instrument_id=instrument_id,
        open=Price(value=open_),
        high=Price(value=high),
        low=Price(value=low),
        close=Price(value=close),
        volume=Quantity(value=volume),
        timeframe=timeframe,
        timestamp=timestamp,
    )