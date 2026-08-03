"""v3 SDK session and services (WS-B, FDS 05 §5, D-8/D-9/D-15/D-16/D-17).

Capability-loud redesign: every public service gates on ``BrokerCapabilities``
and raises typed ``SDKError`` subclasses — never silent ``[]`` or bare
``NotImplementedError`` (D-8). All public methods are sync (D-9). Services are
session-owned, long-lived singletons created at ``start()`` (D-1/D-17).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from tradex_v3.adapters.capabilities import BrokerCapabilities, require_capability
from tradex_v3.domain.enums import OrderStatus, OrderType, Timeframe
from tradex_v3.domain.errors import (
    CapabilityNotSupportedError,
    OrderRejectedError,
    SessionStateError,
)
from tradex_v3.domain.execution import (
    AccountSnapshot,
    Order,
    OrderReceipt,
    OrderRequest,
    PortfolioSnapshot,
    Position,
)
from tradex_v3.domain.instruments import Equity, Future, Index, Instrument, Option
from tradex_v3.domain.market import Depth, HistoricalSeries, Quote
from tradex_v3.domain.options import OptionChain
from tradex_v3.domain.strategy import ScannerDefinition, ScannerResult
from tradex_v3.domain.value_objects import OrderId, Price
from tradex_v3.sdk.streaming import StreamSubscription


class SessionState(StrEnum):
    """Session lifecycle (FDS §7.1, D-17): one-way NEW -> ... -> STOPPED."""

    NEW = "NEW"
    CONFIGURED = "CONFIGURED"
    INITIALIZED = "INITIALIZED"
    READY = "READY"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"


def _broker_capabilities(broker: Any) -> BrokerCapabilities:
    """Fail-closed: a broker without a capabilities table claims nothing."""
    try:
        caps = broker.capabilities
    except AttributeError:
        return BrokerCapabilities()
    return caps or BrokerCapabilities()


def _as_order_id(value: Any) -> OrderId:
    return value if isinstance(value, OrderId) else OrderId(value=str(value))


# ---------------------------------------------------------------------------
# Services (FDS 05 §5.2-§5.6)
# ---------------------------------------------------------------------------


class MarketService:
    """Quote/ltp/depth/history/search/option-chain (D-4/D-5)."""

    def __init__(self, broker: Any, capabilities: BrokerCapabilities) -> None:
        self._broker = broker
        self._capabilities = capabilities

    def quote(self, instrument: Instrument) -> Quote:
        return self._broker.get_quote(instrument)

    def ltp(self, instrument: Instrument) -> Price:
        return self._broker.ltp(instrument)

    def depth(self, instrument: Instrument) -> Depth:
        return self._broker.depth(instrument)

    def history(
        self,
        instrument: Instrument,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        return self._broker.history(instrument, timeframe, start, end)

    def search(self, query: str) -> list[Instrument]:
        return list(self._broker.search(query))

    def option_chain(
        self,
        underlying: Instrument,
        expiry: date | str | None = None,
    ) -> OptionChain:
        require_capability(self._capabilities, "supports_option_chain")
        if expiry is None:
            return self._broker.get_option_chain(underlying)
        return self._broker.get_option_chain(underlying, expiry)


class TradeService:
    """Order placement, cancel/modify (D-8, D-14)."""

    _TYPE_CAPABILITY = {
        OrderType.MARKET: "supports_market_order",
        OrderType.LIMIT: "supports_limit_order",
        OrderType.STOP: "supports_stop_order",
        OrderType.STOP_LIMIT: "supports_stop_order",
    }

    def __init__(
        self,
        broker: Any,
        capabilities: BrokerCapabilities,
        order_gate: Callable[[], None] | None = None,
        execution_engine: Any | None = None,
    ) -> None:
        self._broker = broker
        self._capabilities = capabilities
        self._order_gate = order_gate
        self._execution_engine = execution_engine

    def _require_order_gate(self) -> None:
        if self._order_gate is not None:
            self._order_gate()

    def bind_execution_engine(self, execution_engine: Any) -> None:
        """Bind the canonical mutation spine after runtime composition."""
        self._execution_engine = execution_engine

    def place_order(self, request: OrderRequest) -> OrderReceipt:
        self._require_order_gate()
        cap = self._TYPE_CAPABILITY.get(request.order_type)
        if cap is not None:
            require_capability(self._capabilities, cap)
        if self._execution_engine is not None:
            return self._execution_engine.submit(request)
        return OrderReceipt(
            order_id=_as_order_id(self._broker.submit_order(request)),
            status=OrderStatus.SUBMITTED,
        )

    def cancel_order(self, order_id: OrderId) -> Order:
        self._require_order_gate()
        require_capability(self._capabilities, "supports_cancel")
        return self._broker.cancel_order(order_id)

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        self._require_order_gate()
        require_capability(self._capabilities, "supports_modify")
        return self._broker.modify_order(order_id, request)

    def get_order(self, order_id: OrderId) -> Order:
        return self._broker.get_order(order_id)

    def get_orderbook(self) -> list[Order]:
        return list(self._broker.get_orderbook())


class PortfolioService:
    """Positions, holdings, account, portfolio snapshots (D-13)."""

    def __init__(self, broker: Any) -> None:
        self._broker = broker

    def get_positions(self) -> list[Position]:
        return list(self._broker.get_positions())

    def get_holdings(self) -> list[Position]:
        return list(self._broker.get_holdings())

    def get_account(self) -> AccountSnapshot:
        return self._broker.get_account()

    def get_portfolio(self) -> PortfolioSnapshot:
        return self._broker.get_portfolio()


class ScannerService:
    """Scanner execution over a bound engine (D-15); no engine => loud error."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    def run(self, definition: ScannerDefinition) -> list[ScannerResult]:
        if self._engine is None:
            raise CapabilityNotSupportedError("scanner engine is not bound to this session")
        return list(self._engine.run(definition))

    def top(self, definition: ScannerDefinition, limit: int = 20) -> list[ScannerResult]:
        if self._engine is None:
            raise CapabilityNotSupportedError("scanner engine is not bound to this session")
        return list(self._engine.top(definition, limit))


class StreamService:
    """Live subscription surface (D-15); no backend => loud error."""

    def __init__(self, backend: Any, capabilities: BrokerCapabilities) -> None:
        self._backend = backend
        self._capabilities = capabilities

    def subscribe_quotes(
        self,
        instruments: list[Instrument],
        handler: object,
    ) -> StreamSubscription:
        if self._backend is None:
            raise CapabilityNotSupportedError("stream backend is not bound to this session")
        return self._backend.subscribe_quotes(instruments, handler)

    def subscribe_orders(self, handler: object) -> StreamSubscription:
        if self._backend is None:
            raise CapabilityNotSupportedError("stream backend is not bound to this session")
        return self._backend.subscribe_orders(handler)

    def subscribe_positions(self, handler: object) -> StreamSubscription:
        require_capability(self._capabilities, "supports_portfolio_stream")
        if self._backend is None:
            raise CapabilityNotSupportedError("stream backend is not bound to this session")
        return self._backend.subscribe_positions(handler)

    def unsubscribe(self, subscription: StreamSubscription) -> None:
        if self._backend is None:
            raise CapabilityNotSupportedError("stream backend is not bound to this session")
        self._backend.unsubscribe(subscription)

    def close(self) -> None:
        if self._backend is not None:
            self._backend.close()


class AnalyticsService:
    """Indicator/report evaluation over a bound engine (D-15)."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    def indicator(
        self,
        series: HistoricalSeries,
        name: str,
        **params: object,
    ) -> HistoricalSeries:
        if self._engine is None:
            raise CapabilityNotSupportedError("analytics engine is not bound to this session")
        return self._engine.indicator(series, name, **params)

    def indicators(
        self,
        series: HistoricalSeries,
        names: list[str],
        **params: object,
    ) -> HistoricalSeries:
        if self._engine is None:
            raise CapabilityNotSupportedError("analytics engine is not bound to this session")
        return self._engine.indicators(series, names, **params)

    def report(
        self,
        name: str,
        series: HistoricalSeries,
        **params: object,
    ) -> dict[str, object]:
        if self._engine is None:
            raise CapabilityNotSupportedError("analytics engine is not bound to this session")
        return self._engine.report(name, series, **params)


class ExtensionService:
    """Capability-exposed broker features (D-16): super/forever/slice order, eDIS."""

    def __init__(
        self,
        broker: Any,
        capabilities: BrokerCapabilities,
        order_gate: Callable[[], None] | None = None,
    ) -> None:
        self._broker = broker
        self._capabilities = capabilities
        self._order_gate = order_gate

    def _require_order_gate(self) -> None:
        if self._order_gate is not None:
            self._order_gate()

    @staticmethod
    def _receipt(order_id: OrderId) -> OrderReceipt:
        return OrderReceipt(order_id=_as_order_id(order_id), status=OrderStatus.SUBMITTED)

    def super_order(self, request: OrderRequest) -> OrderReceipt:
        self._require_order_gate()
        require_capability(self._capabilities, "supports_super_order")
        return self._receipt(self._broker.submit_super_order(request))

    def forever_order(self, request: OrderRequest) -> OrderReceipt:
        self._require_order_gate()
        require_capability(self._capabilities, "supports_forever_order")
        return self._receipt(self._broker.submit_forever_order(request))

    def slice_order(
        self,
        request: OrderRequest,
        slices: int,
        interval: timedelta | None = None,
    ) -> list[OrderReceipt]:
        self._require_order_gate()
        require_capability(self._capabilities, "supports_slice_order")
        order_ids = self._broker.submit_slice_order(request, slices, interval)
        return [self._receipt(oid) for oid in order_ids]

    def edis(self, request: OrderRequest) -> OrderReceipt:
        self._require_order_gate()
        require_capability(self._capabilities, "supports_edis")
        return self._receipt(self._broker.submit_edis(request))


# ---------------------------------------------------------------------------
# TradingSession (D-1/D-17)
# ---------------------------------------------------------------------------


class TradingSession:
    """Session-owned services + one-way lifecycle.

    Instrument factories are pure value constructors (D-1) and work in any
    state; service accessors raise ``SessionStateError`` unless the session is
    READY/RUNNING (D-17).
    """

    def __init__(
        self,
        broker: Any,
        scanner_engine: Any = None,
        stream_backend: Any = None,
        analytics_engine: Any = None,
        live_orders_enabled: bool = True,
        execution_engine: Any | None = None,
    ) -> None:
        self._broker = broker
        self._scanner_engine = scanner_engine
        self._stream_backend = stream_backend
        self._analytics_engine = analytics_engine
        self._execution_engine = execution_engine
        self._live_orders_enabled = live_orders_enabled
        self._state = SessionState.NEW
        self._services: dict[str, Any] = {}

    @property
    def state(self) -> SessionState:
        return self._state

    # -- lifecycle ---------------------------------------------------------------

    def start(self) -> None:
        if self._state is not SessionState.NEW:
            raise SessionStateError(f"cannot start session from state {self._state.value}")
        if self._broker is None:
            raise SessionStateError("no broker bound to session")
        self._broker.connect()
        caps = _broker_capabilities(self._broker)

        def order_gate() -> None:
            if not self._live_orders_enabled:
                raise OrderRejectedError("live order gate disabled")

        self._services = {
            "market": MarketService(self._broker, caps),
            "trade": TradeService(
                self._broker,
                caps,
                order_gate,
                execution_engine=self._execution_engine,
            ),
            "portfolio": PortfolioService(self._broker),
            "scanner": ScannerService(self._scanner_engine),
            "stream": StreamService(self._stream_backend, caps),
            "analytics": AnalyticsService(self._analytics_engine),
            "extension": ExtensionService(self._broker, caps, order_gate),
        }
        self._state = SessionState.READY

    def bind_execution_engine(self, execution_engine: Any) -> None:
        """Attach the canonical execution spine to the already-built trade service."""
        if self._state not in {SessionState.READY, SessionState.RUNNING}:
            raise SessionStateError("execution engine binding requires a started session")
        self._execution_engine = execution_engine
        trade = self._services.get("trade")
        if isinstance(trade, TradeService):
            trade.bind_execution_engine(execution_engine)

    def close(self) -> None:
        if self._state is SessionState.STOPPED:
            return
        self._state = SessionState.STOPPED
        if self._stream_backend is not None:
            self._stream_backend.close()
        if self._broker is not None:
            self._broker.close()

    # -- service accessors --------------------------------------------------------

    def _require_ready(self, name: str) -> Any:
        if self._state not in {SessionState.READY, SessionState.RUNNING}:
            raise SessionStateError(
                f"{name}() requires a started session (state={self._state.value})"
            )
        return self._services[name]

    def market(self) -> MarketService:
        service = self._require_ready("market")
        assert isinstance(service, MarketService)
        return service

    def trade(self) -> TradeService:
        service = self._require_ready("trade")
        assert isinstance(service, TradeService)
        return service

    def portfolio(self) -> PortfolioService:
        service = self._require_ready("portfolio")
        assert isinstance(service, PortfolioService)
        return service

    def scanner(self) -> ScannerService:
        service = self._require_ready("scanner")
        assert isinstance(service, ScannerService)
        return service

    def stream(self) -> StreamService:
        service = self._require_ready("stream")
        assert isinstance(service, StreamService)
        return service

    def analytics(self) -> AnalyticsService:
        service = self._require_ready("analytics")
        assert isinstance(service, AnalyticsService)
        return service

    def extension(self) -> ExtensionService:
        service = self._require_ready("extension")
        assert isinstance(service, ExtensionService)
        return service

    # -- instrument factories (D-1: pure value constructors, any state) -----------

    def equity(self, exchange: str, symbol: str) -> Equity:
        return Equity.of(exchange, symbol)

    def index(self, exchange: str, symbol: str) -> Index:
        return Index.of(exchange, symbol)

    def future(self, exchange: str, underlying: str, expiry: date) -> Future:
        return Future.of(exchange, underlying, expiry)

    def option(
        self,
        exchange: str,
        underlying: str,
        expiry: date,
        strike: Price | Decimal | float,
        right: str,
    ) -> Option:
        strike_value: Decimal | float = strike.value if isinstance(strike, Price) else strike
        return Option.of(exchange, underlying, expiry, strike_value, right)


__all__ = [
    "AnalyticsService",
    "ExtensionService",
    "MarketService",
    "PortfolioService",
    "ScannerService",
    "SessionState",
    "StreamService",
    "TradeService",
    "TradingSession",
]
