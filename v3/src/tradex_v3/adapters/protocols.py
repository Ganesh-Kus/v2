"""Broker adapter contracts (02-broker-capabilities.md, D-16).

``BrokerAdapter`` is the full adapter surface a broker plugin must satisfy.
``ExtensionAdapter`` adds the capability-exposed broker-specific features
(super/forever/slice order, eDIS) — a plain adapter is not an extension
adapter (test-enforced).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Protocol, runtime_checkable

from tradex_v3.adapters.capabilities import BrokerCapabilities
from tradex_v3.domain.enums import Timeframe
from tradex_v3.domain.execution import (
    AccountSnapshot,
    Order,
    OrderRequest,
    PortfolioSnapshot,
    Position,
)
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.market import Depth, HistoricalSeries, Quote
from tradex_v3.domain.options import OptionChain
from tradex_v3.domain.value_objects import OrderId, Price


@runtime_checkable
class BrokerAdapter(Protocol):
    """Full adapter surface: lifecycle, orders, portfolio, market data, instruments."""

    capabilities: BrokerCapabilities

    def connect(self) -> None: ...
    def close(self) -> None: ...

    # orders
    def submit_order(self, request: OrderRequest) -> OrderId: ...
    def cancel_order(self, order_id: OrderId) -> Order: ...
    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order: ...
    def get_order(self, order_id: OrderId) -> Order: ...
    def get_orderbook(self) -> list[Order]: ...

    # portfolio
    def get_positions(self) -> list[Position]: ...
    def get_holdings(self) -> list[Position]: ...
    def get_account(self) -> AccountSnapshot: ...
    def get_portfolio(self) -> PortfolioSnapshot: ...

    # market data
    def get_quote(self, instrument: Instrument) -> Quote: ...
    def ltp(self, instrument: Instrument) -> Price: ...
    def depth(self, instrument: Instrument) -> Depth: ...
    def history(
        self,
        instrument: Instrument,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries: ...
    def get_option_chain(
        self,
        underlying: Instrument,
        expiry: date | str | None = None,
    ) -> OptionChain: ...
    def search(self, query: str) -> list[Instrument]: ...

    # instruments
    def load_instruments(self) -> None: ...


@runtime_checkable
class ExtensionAdapter(BrokerAdapter, Protocol):
    """Capability-exposed broker extensions (D-16). Delegation targets for
    ``ExtensionService`` — never reached without the capability gate passing."""

    def submit_super_order(self, request: OrderRequest) -> OrderId: ...
    def submit_forever_order(self, request: OrderRequest) -> OrderId: ...
    def submit_slice_order(
        self,
        request: OrderRequest,
        slices: int,
        interval: timedelta | None,
    ) -> list[OrderId]: ...
    def submit_edis(self, request: OrderRequest) -> OrderId: ...


__all__ = ["BrokerAdapter", "ExtensionAdapter"]
