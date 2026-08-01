"""DhanBroker — capability-truthful Dhan adapter surface (F19, D-27).

Satisfies the frozen ``BrokerAdapter`` + ``ExtensionAdapter`` protocols with
``dhan_capabilities()``. Without a bound transport it is capability-loud:
market-data/order/portfolio calls raise ``BrokerUnavailableError`` while
``capabilities``, ``load_instruments`` (wire registration) and search stay usable.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any

from tradex_v3.adapters.capabilities import dhan_capabilities, require_capability
from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.dhan_client import DhanApiClient
from tradex_v3.brokers.dhan_instruments import load_dhan_rows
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
from tradex_v3.infra.token_lifecycle import TokenLifecyclePort

_DHAN_UNIVERSE = ("RELIANCE", "TCS", "INFY", "HDFCBANK", "NIFTY")


class DhanBroker:
    """ExtensionAdapter per dhan_capabilities() (super/forever/slice/eDIS)."""

    def __init__(
        self,
        transport: Any | None = None,
        wire: Any | None = None,
        registry: InstrumentRegistry | None = None,
    ) -> None:
        self.capabilities = dhan_capabilities()
        self._transport = transport
        self._wire = wire
        self._registry = registry or InstrumentRegistry()
        self._loaded_instruments: list[Instrument] = []
        self._connected = False

    @classmethod
    def from_fetch(
        cls,
        *,
        fetch: Callable[..., tuple[int, Any]],
        registry: InstrumentRegistry | None = None,
        client_id: str = "",
        access_token: str | None = None,
        token_manager: TokenLifecyclePort | None = None,
        base_url: str = "https://api.dhan.co/v2",
        **http_options: Any,
    ) -> DhanBroker:
        """Build a Dhan adapter over an injected resilient HTTP fetch."""
        resolved_registry = registry or InstrumentRegistry()
        client = DhanApiClient.from_fetch(
            fetch=fetch,
            registry=resolved_registry,
            client_id=client_id,
            access_token=access_token,
            token_manager=token_manager,
            base_url=base_url,
            **http_options,
        )
        return cls(transport=client, registry=resolved_registry)

    # -- lifecycle ---------------------------------------------------------------

    def connect(self) -> None:
        if self._transport is None:
            raise BrokerUnavailableError("dhan transport not bound")
        self._connected = True

    def close(self) -> None:
        self._connected = False

    def _require(self) -> None:
        if self._transport is None or not self._connected:
            raise BrokerUnavailableError("dhan broker not connected")

    # -- orders --------------------------------------------------------------------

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

    # -- portfolio ---------------------------------------------------------------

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

    # -- market data --------------------------------------------------------------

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

    def get_option_chain(
        self,
        underlying: Instrument,
        expiry: date | str | None = None,
    ) -> OptionChain:
        require_capability(self.capabilities, "supports_option_chain")
        self._require()
        if expiry is None:
            return self._transport.get_option_chain(underlying)
        return self._transport.get_option_chain(underlying, expiry)

    def search(self, query: str) -> list[Instrument]:
        q = query.strip().upper()
        universe = self._universe()
        return [i for i in universe if q in i.symbol.upper()]

    # -- instruments ----------------------------------------------------------------

    def load_instruments(
        self,
        rows: Iterable[Mapping[str, Any]] | None = None,
    ) -> None:
        """Load a decoded Dhan master, or the deterministic fallback universe.

        Network/download orchestration stays outside the adapter; callers pass
        decoded rows from a credentialed transport or a local CSV reader.
        """
        if rows is not None:
            self._loaded_instruments = load_dhan_rows(rows, self._registry)
            return
        for symbol in _DHAN_UNIVERSE:
            iid = InstrumentId.equity("NSE", symbol)
            self._registry.register(iid, {"key": f"NSE:{symbol}"})
            self._registry.add_alias(symbol, iid)

    @property
    def registry(self) -> InstrumentRegistry:
        return self._registry

    def _universe(self) -> list[Instrument]:
        fallback = [Equity.of("NSE", s) for s in _DHAN_UNIVERSE]
        by_id = {str(item.instrument_id): item for item in fallback}
        by_id.update({str(item.instrument_id): item for item in self._loaded_instruments})
        return list(by_id.values())

    # -- extensions (D-16) ------------------------------------------------------------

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
        interval: timedelta | None,
    ) -> list[OrderId]:
        require_capability(self.capabilities, "supports_slice_order")
        self._require()
        return list(self._transport.submit_slice_order(request, slices, interval))

    def submit_edis(self, request: OrderRequest) -> OrderId:
        require_capability(self.capabilities, "supports_edis")
        self._require()
        return self._transport.submit_edis(request)


__all__ = ["DhanBroker"]
