"""UpstoxBroker — capability-truthful Upstox adapter surface (F20, D-28).

Satisfies the frozen ``BrokerAdapter`` + ``ExtensionAdapter`` protocols with
``upstox_capabilities()`` (forever/slice; no super-order/eDIS). Without a bound
transport it is capability-loud: market-data/order/portfolio calls raise
``BrokerUnavailableError`` while ``capabilities`` and ``load_instruments``
(wire registration) stay usable.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from tradex_v3.adapters.capabilities import require_capability, upstox_capabilities
from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.domain.enums import Timeframe
from tradex_v3.domain.errors import BrokerUnavailableError
from tradex_v3.domain.execution import (
    AccountSnapshot,
    Order,
    OrderRequest,
    PortfolioSnapshot,
    Position,
)
from tradex_v3.domain.instruments import Equity, Instrument
from tradex_v3.domain.market import Depth, HistoricalSeries, Quote
from tradex_v3.domain.options import OptionChain
from tradex_v3.domain.value_objects import InstrumentId, OrderId, Price

_UPSTOX_UNIVERSE = ("RELIANCE", "TCS", "INFY", "HDFCBANK", "NIFTY")


class UpstoxBroker:
    """ExtensionAdapter per upstox_capabilities() (forever/slice only)."""

    def __init__(
        self,
        transport: Any | None = None,
        wire: Any | None = None,
        registry: InstrumentRegistry | None = None,
    ) -> None:
        self.capabilities = upstox_capabilities()
        self._transport = transport
        self._wire = wire
        self._registry = registry or InstrumentRegistry()
        self._connected = False

    # -- lifecycle -----------------------------------------------------------------

    def connect(self) -> None:
        if self._transport is None:
            raise BrokerUnavailableError("upstox transport not bound")
        self._connected = True

    def close(self) -> None:
        self._connected = False

    def _require(self) -> None:
        if self._transport is None or not self._connected:
            raise BrokerUnavailableError("upstox broker not connected")

    # -- orders ----------------------------------------------------------------------

    def submit_order(self, request: OrderRequest) -> OrderId:
        self._require()
        return self._transport.submit_order(request)

    def cancel_order(self, order_id: OrderId) -> Order:
        self._require()
        return self._transport.cancel_order(order_id)

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        self._require()
        return self._transport.modify_order(order_id, request)

    def get_order(self, order_id: OrderId) -> Order:
        self._require()
        return self._transport.get_order(order_id)

    def get_orderbook(self) -> list[Order]:
        self._require()
        return list(self._transport.get_orderbook())

    # -- portfolio -------------------------------------------------------------------

    def get_positions(self) -> list[Position]:
        self._require()
        return list(self._transport.get_positions())

    def get_holdings(self) -> list[Position]:
        self._require()
        return list(self._transport.get_holdings())

    def get_account(self) -> AccountSnapshot:
        self._require()
        return self._transport.get_account()

    def get_portfolio(self) -> PortfolioSnapshot:
        self._require()
        return self._transport.get_portfolio()

    # -- market data ------------------------------------------------------------------

    def get_quote(self, instrument: Instrument) -> Quote:
        self._require()
        return self._transport.get_quote(instrument)

    def ltp(self, instrument: Instrument) -> Price:
        self._require()
        return self._transport.ltp(instrument)

    def depth(self, instrument: Instrument) -> Depth:
        self._require()
        return self._transport.depth(instrument)

    def history(
        self,
        instrument: Instrument,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        self._require()
        return self._transport.history(instrument, timeframe, start, end)

    def get_option_chain(self, underlying: Instrument) -> OptionChain:
        require_capability(self.capabilities, "supports_option_chain")
        self._require()
        return self._transport.get_option_chain(underlying)

    def search(self, query: str) -> list[Instrument]:
        q = query.strip().upper()
        return [i for i in self._universe() if q in i.symbol.upper()]

    # -- instruments ------------------------------------------------------------------

    def load_instruments(self) -> None:
        for symbol in _UPSTOX_UNIVERSE:
            iid = InstrumentId.equity("NSE", symbol)
            self._registry.register(iid, {"key": f"NSE:{symbol}"})
            self._registry.add_alias(symbol, iid)

    def _universe(self) -> list[Instrument]:
        return [Equity.of("NSE", s) for s in _UPSTOX_UNIVERSE]

    # -- extensions (D-16) ---------------------------------------------------------------

    def submit_super_order(self, request: OrderRequest) -> OrderId:
        require_capability(self.capabilities, "supports_super_order")
        self._require()
        return self._transport.submit_super_order(request)

    def submit_forever_order(self, request: OrderRequest) -> OrderId:
        require_capability(self.capabilities, "supports_forever_order")
        self._require()
        return self._transport.submit_forever_order(request)

    def submit_slice_order(
        self,
        request: OrderRequest,
        slices: int,
        interval: object | None,
    ) -> list[OrderId]:
        require_capability(self.capabilities, "supports_slice_order")
        self._require()
        return list(self._transport.submit_slice_order(request, slices, interval))

    def submit_edis(self, request: OrderRequest) -> OrderId:
        require_capability(self.capabilities, "supports_edis")
        self._require()
        return self._transport.submit_edis(request)


__all__ = ["UpstoxBroker"]
