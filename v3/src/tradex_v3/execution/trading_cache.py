"""In-memory trading cache: orders / positions / quotes (F13, D-18)."""

from __future__ import annotations

from tradex_v3.domain.execution import Order, Position
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.market import Quote
from tradex_v3.domain.value_objects import InstrumentId, OrderId


class TradingCache:
    """Plain dict-backed store. Snapshots hold live domain objects; persist them
    via the objects' to_dict()/from_dict() (D-10) if JSON output is needed."""

    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}
        self._positions: dict[str, Position] = {}
        self._quotes: dict[str, Quote] = {}

    # -- orders ------------------------------------------------------------------

    def set_order(self, order: Order) -> None:
        self._orders[order.order_id.value] = order

    def get_order(self, order_id: OrderId | str) -> Order | None:
        key = order_id.value if isinstance(order_id, OrderId) else order_id
        return self._orders.get(key)

    def all_orders(self) -> list[Order]:
        return list(self._orders.values())

    # -- positions ----------------------------------------------------------------

    @staticmethod
    def _instrument_key(instrument: Instrument | InstrumentId | str) -> str:
        if isinstance(instrument, Instrument):
            return str(instrument.instrument_id)
        if isinstance(instrument, InstrumentId):
            return str(instrument)
        return instrument

    def set_position(self, position: Position) -> None:
        self._positions[self._instrument_key(position.instrument)] = position

    def get_position(self, instrument: Instrument | InstrumentId | str) -> Position | None:
        return self._positions.get(self._instrument_key(instrument))

    def all_positions(self) -> list[Position]:
        return list(self._positions.values())

    # -- quotes --------------------------------------------------------------------

    def set_quote(self, quote: Quote) -> None:
        self._quotes[self._instrument_key(quote.instrument)] = quote

    def get_quote(self, instrument: Instrument | InstrumentId | str) -> Quote | None:
        return self._quotes.get(self._instrument_key(instrument))

    # -- snapshots ------------------------------------------------------------------

    def snapshot(self) -> dict[str, dict]:
        return {
            "orders": dict(self._orders),
            "positions": dict(self._positions),
            "quotes": dict(self._quotes),
        }

    def restore(self, snapshot: dict[str, dict]) -> None:
        self._orders = dict(snapshot.get("orders", {}))
        self._positions = dict(snapshot.get("positions", {}))
        self._quotes = dict(snapshot.get("quotes", {}))


__all__ = ["TradingCache"]
