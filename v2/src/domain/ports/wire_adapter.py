"""WireAdapter protocol — broker-native ↔ domain type translation.

Defines the contract that every broker plugin's wire adapter (UpstoxWire,
DhanWire, PaperWire, etc.) must satisfy so that broker-agnostic adapters
(orders, market_data, portfolio, instruments) can depend on the Protocol
instead of concrete wire classes.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Mapping, Protocol, runtime_checkable

from domain.commands import PlaceOrderCommand
from domain.entities import Account, Bar, DepthLevel, Instrument, MarketDepth, Order, Position, Quote
from domain.value_objects import (
    AccountId,
    CorrelationId,
    InstrumentId,
    Money,
    OrderId,
    Price,
    Quantity,
    TimeFrame,
)


@runtime_checkable
class WireAdapter(Protocol):
    """Protocol for broker-native ↔ domain type translation.

    Each broker plugin provides an implementation that knows how to:
    - Translate broker-native dicts/responses → domain entities (to_*)
    - Translate domain commands/entities → broker-native request bodies (from_*)
    - Resolve instrument identifiers between canonical and broker-native forms
    """

    # ──────────────────────────────────────────────────────────────────────
    # Shared scalar normalization (also on BaseWireAdapter)
    # ──────────────────────────────────────────────────────────────────────
    @staticmethod
    def to_decimal(value: Any) -> Decimal: ...
    @staticmethod
    def to_datetime(value: Any) -> datetime: ...
    @staticmethod
    def enum_value(value: Any) -> Any: ...

    # ──────────────────────────────────────────────────────────────────────
    # Instrument resolution
    # ──────────────────────────────────────────────────────────────────────
    def instrument_key(self, instrument_id: InstrumentId) -> str:
        """Broker-native instrument key for the given canonical InstrumentId."""
        ...

    def register_key(
        self,
        instrument_id: InstrumentId,
        key: str,
        *,
        symbol: str | None = None,
        exchange: str | None = None,
        instrument_type: str | None = None,
        underlying: str | None = None,
        expiry: str | None = None,
        strike: Any | None = None,
        option_type: str | None = None,
        canonical_symbol: str | None = None,
    ) -> None:
        """Register a broker-native key for a canonical InstrumentId."""
        ...

    def register_bulk(self, rows: list[dict], *, source: str = "bulk") -> None:
        """Atomic bulk load of instrument master rows."""
        ...

    def _canon_iid(self, raw_id: str) -> InstrumentId:
        """Resolve broker-native instrument key → canonical InstrumentId."""
        ...

    def response_key(self, instrument_id: InstrumentId) -> str:
        """Broker response key (e.g., EXCHANGE:SYMBOL) for quote/ltp lookups."""
        ...

    def get_segment(self, instrument_id: InstrumentId) -> str:
        """Broker segment code (e.g., NSE_EQ, NSE_FO) for an instrument."""
        ...

    # ──────────────────────────────────────────────────────────────────────
    # Market data — native response → domain
    # ──────────────────────────────────────────────────────────────────────
    def to_quote(self, native: Mapping[str, Any], *, instrument_id: InstrumentId) -> Quote: ...

    def to_ltp(self, native: Mapping[str, Any], *, instrument_id: InstrumentId) -> Price: ...

    def to_depth(self, native: Mapping[str, Any], *, instrument_id: InstrumentId) -> MarketDepth: ...

    def to_bar(self, native: Mapping[str, Any], *, instrument_id: InstrumentId, timeframe: TimeFrame) -> Bar: ...

    # ──────────────────────────────────────────────────────────────────────
    # Orders — domain command → native request body / native response → domain
    # ──────────────────────────────────────────────────────────────────────
    def from_place_command(self, command: PlaceOrderCommand) -> dict[str, Any]: ...

    def to_order_id(self, native: Mapping[str, Any]) -> OrderId: ...

    def to_order_status(self, native_status: str) -> Any: ...  # domain.enums.OrderStatus

    def to_order(self, native: Mapping[str, Any]) -> Order: ...

    # ──────────────────────────────────────────────────────────────────────
    # Portfolio — native response → domain
    # ──────────────────────────────────────────────────────────────────────
    def to_position(self, native: Mapping[str, Any]) -> Position: ...

    def to_account(self, native: Mapping[str, Any]) -> Account: ...

    # ──────────────────────────────────────────────────────────────────────
    # Instruments — native response → domain
    # ──────────────────────────────────────────────────────────────────────
    def to_instrument(self, native: Mapping[str, Any]) -> Instrument: ...


# ──────────────────────────────────────────────────────────────────────
# Backward-compatible alias
# ──────────────────────────────────────────────────────────────────────
WireAdapterPort = WireAdapter

__all__ = ["WireAdapter", "WireAdapterPort"]