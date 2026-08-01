"""UpstoxBroker — capability-truthful Upstox adapter surface (F20, D-28).

Satisfies the frozen ``BrokerAdapter`` + ``ExtensionAdapter`` protocols with
``upstox_capabilities()`` (forever/slice; no super-order/eDIS). Without a bound
transport it is capability-loud: market-data/order/portfolio calls raise
``BrokerUnavailableError`` while ``capabilities`` and ``load_instruments``
(wire registration) stay usable.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any

from tradex_v3.adapters.capabilities import require_capability, upstox_capabilities
from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.upstox_client import UpstoxApiClient
from tradex_v3.brokers.upstox_instruments import load_upstox_rows
from tradex_v3.domain.enums import Timeframe
from tradex_v3.domain.errors import BrokerUnavailableError, CapabilityNotSupportedError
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
        self._loaded_instruments: list[Instrument] = []
        self._connected = False

    @classmethod
    def from_fetch(
        cls,
        *,
        fetch: Callable[..., tuple[int, Any]],
        registry: InstrumentRegistry | None = None,
        access_token: str = "",
        token_manager: TokenLifecyclePort | None = None,
        base_url: str = "https://api.upstox.com/v2",
        base_hft: str = "https://api-hft.upstox.com/v3",
        base_v3: str = "https://api.upstox.com/v3",
        **http_options: Any,
    ) -> UpstoxBroker:
        """Build an Upstox adapter over an injected resilient HTTP fetch."""
        resolved_registry = registry or InstrumentRegistry()
        client = UpstoxApiClient.from_fetch(
            fetch=fetch,
            registry=resolved_registry,
            access_token=access_token,
            token_manager=token_manager,
            base_url=base_url,
            base_hft=base_hft,
            base_v3=base_v3,
            **http_options,
        )
        return cls(transport=client, registry=resolved_registry)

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

    def get_option_chain(
        self,
        underlying: Instrument,
        expiry: date | str | None = None,
    ) -> OptionChain:
        require_capability(self.capabilities, "supports_option_chain")
        if expiry is None:
            raise CapabilityNotSupportedError(
                "Upstox option-chain requests require an explicit expiry"
            )
        self._require()
        return self._transport.get_option_chain(underlying, expiry)

    def search(self, query: str) -> list[Instrument]:
        q = query.strip().upper()
        universe = self._universe()
        return [i for i in universe if q in i.symbol.upper()]

    # -- instruments ------------------------------------------------------------------

    def load_instruments(
        self,
        rows: Iterable[Mapping[str, Any]] | None = None,
    ) -> None:
        """Load decoded Upstox instrument rows or the deterministic fallback.

        HTTP download/authentication remains injected at the application edge;
        this method only owns canonicalization and registry population.
        """
        if rows is not None:
            self._loaded_instruments = load_upstox_rows(rows, self._registry)
            return
        for symbol in _UPSTOX_UNIVERSE:
            iid = InstrumentId.equity("NSE", symbol)
            self._registry.register(iid, {"key": f"NSE:{symbol}"})
            self._registry.add_alias(symbol, iid)

    @property
    def registry(self) -> InstrumentRegistry:
        return self._registry

    def _universe(self) -> list[Instrument]:
        fallback = [Equity.of("NSE", s) for s in _UPSTOX_UNIVERSE]
        by_id = {str(item.instrument_id): item for item in fallback}
        by_id.update({str(item.instrument_id): item for item in self._loaded_instruments})
        return list(by_id.values())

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
        interval: timedelta | None,
    ) -> list[OrderId]:
        require_capability(self.capabilities, "supports_slice_order")
        self._require()
        return list(self._transport.submit_slice_order(request, slices, interval))

    def submit_edis(self, request: OrderRequest) -> OrderId:
        require_capability(self.capabilities, "supports_edis")
        self._require()
        return self._transport.submit_edis(request)


__all__ = ["UpstoxBroker"]
