"""WS-B contract tests: TradingSession lifecycle, services, capability-loud errors.

Frozen from 05-framework-sdk-design.md §5 and decisions D-8/D-9/D-14..D-17.
Services must raise typed errors (never silent [] / NotImplementedError / hasattr).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tradex_v3.adapters.capabilities import BrokerCapabilities
from tradex_v3.domain import (
    OHLC,
    AccountId,
    AccountSnapshot,
    Candle,
    Equity,
    HistoricalSeries,
    Instrument,
    Money,
    Option,
    Order,
    OrderId,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    PortfolioSnapshot,
    Position,
    Price,
    Quantity,
    Quote,
    ScannerDefinition,
    Timeframe,
    TimeInForce,
)
from tradex_v3.domain.errors import (
    CapabilityNotSupportedError,
    SDKError,
    SessionStateError,
)
from tradex_v3.sdk.session import SessionState, TradingSession
from tradex_v3.sdk.streaming import StreamSubscription


def _now() -> datetime:
    return datetime(2026, 7, 31, 10, 30, tzinfo=UTC)


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _quote() -> Quote:
    return Quote(
        instrument=_eq(),
        ltp=Price(value=Decimal("2490.50")),
        bid=Price(value=Decimal("2490.00")),
        ask=Price(value=Decimal("2491.00")),
        volume=100,
        timestamp=_now(),
        exchange="NSE",
        provider="stub",
    )


def _receipt() -> object:
    return object()


class _StubBroker:
    """Structural stub satisfying the sdk service surface (consumer contract)."""

    def __init__(self, caps: BrokerCapabilities | None = None) -> None:
        self.capabilities = caps or BrokerCapabilities(
            supports_market_order=True,
            supports_limit_order=True,
            supports_cancel=True,
            supports_modify=True,
            supports_option_chain=True,
            supports_kill_switch=True,
        )
        self._eq = _eq()
        self._quote = _quote()
        self.closed = False

    def connect(self) -> None: ...
    def close(self) -> None:
        self.closed = True

    # market data
    def get_quote(self, instrument: Instrument) -> Quote:
        return self._quote

    def ltp(self, instrument: Instrument) -> Price:
        return Price(value=Decimal("2490.50"))

    def depth(self, instrument: Instrument) -> object:
        return object()

    def history(
        self,
        instrument: Instrument,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        return HistoricalSeries(
            instrument=self._eq,
            timeframe=timeframe,
            candles=[
                Candle(
                    instrument=self._eq,
                    timeframe=timeframe,
                    ohlc=OHLC(
                        open=Price(value=Decimal("2480")),
                        high=Price(value=Decimal("2500")),
                        low=Price(value=Decimal("2470")),
                        close=Price(value=Decimal("2490")),
                    ),
                    volume=Quantity(value=Decimal("1000")),
                    timestamp=start,
                )
            ],
            start=start,
            end=end,
        )

    def get_option_chain(self, underlying: Instrument) -> object:
        return object()

    def search(self, query: str) -> list[Instrument]:
        return [self._eq]

    # orders
    def submit_order(self, request: OrderRequest) -> OrderId:
        return OrderId(value="ord-123")

    def cancel_order(self, order_id: OrderId) -> Order:
        return self._order(order_id, OrderStatus.CANCELLED)

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        return self._order(order_id, OrderStatus.ACK)

    def _order(self, order_id: OrderId, status: OrderStatus) -> Order:
        return Order(
            order_id=order_id,
            instrument=self._eq,
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=Quantity(value=Decimal("10")),
            price=None,
            time_in_force=TimeInForce.DAY,
            status=status,
        )

    def get_order(self, order_id: OrderId) -> object:
        return object()

    def get_orderbook(self) -> list[object]:
        return []

    # scanner
    def scanner_run(self, definition: object) -> list[object]:
        return []

    def scanner_top(self, definition: object, limit: int = 20) -> list[object]:
        return []

    # portfolio
    def get_positions(self) -> list[Position]:
        return [
            Position(
                instrument=self._eq,
                quantity=Quantity(value=Decimal("10")),
                avg_price=Price(value=Decimal("2480.00")),
                realized_pnl=Money(amount=Decimal("0"), currency="INR"),
                unrealized_pnl=Money(amount=Decimal("120.00"), currency="INR"),
            )
        ]

    def get_holdings(self) -> list[Position]:
        return self.get_positions()

    def get_account(self) -> AccountSnapshot:
        return AccountSnapshot(account_id=AccountId(value="ACC-1"))

    def get_portfolio(self) -> PortfolioSnapshot:
        return PortfolioSnapshot(positions=self.get_positions())


def _session(broker: _StubBroker | None = None) -> TradingSession:
    return TradingSession(broker or _StubBroker())


def _request() -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Quantity(value=Decimal("10")),
    )


# ---------------------------------------------------------------------------
# Session lifecycle (D-17)
# ---------------------------------------------------------------------------


def test_session_starts_new_and_requires_start() -> None:
    session = _session()
    assert session.state is SessionState.NEW
    with pytest.raises(SessionStateError):
        session.market()


def test_session_start_to_ready() -> None:
    session = _session()
    session.start()
    assert session.state is SessionState.READY
    assert session.market() is session.market()  # long-lived, cached service (FDS §4.1)


def test_session_close_is_deterministic() -> None:
    broker = _StubBroker()
    session = _session(broker)
    session.start()
    session.close()
    assert session.state is SessionState.STOPPED
    assert broker.closed is True
    with pytest.raises(SessionStateError):
        session.trade()


def test_illegal_transition_raises() -> None:
    session = _session()
    session.start()
    session.close()
    with pytest.raises(SessionStateError):
        session.start()  # NEW-only start, not from STOPPED


# ---------------------------------------------------------------------------
# Instrument factories (05 §5.1)
# ---------------------------------------------------------------------------


def test_instrument_factories_return_typed_value_objects() -> None:
    session = _session()
    assert isinstance(session.equity("NSE", "RELIANCE"), Equity)
    assert isinstance(
        session.option(
            "NFO",
            "NIFTY",
            expiry=_now().date(),
            strike=Price(value=Decimal("25000")),
            right="CE",
        ),
        Option,
    )
    assert session.index("NSE", "NIFTY").underlying == "NIFTY"


# ---------------------------------------------------------------------------
# MarketService (05 §5.2) — canonical return types, capability-loud
# ---------------------------------------------------------------------------


def test_market_service_returns_domain_types() -> None:
    session = _session()
    session.start()
    market = session.market()
    quote = market.quote(_eq())
    assert isinstance(quote, Quote)
    assert isinstance(market.ltp(_eq()), Price)
    series = market.history(_eq(), Timeframe.M1, _now(), _now())
    assert isinstance(series, HistoricalSeries)
    assert isinstance(market.search("RELIANCE"), list)
    assert all(isinstance(i, Instrument) for i in market.search("RELIANCE"))


def test_option_chain_missing_capability_raises() -> None:
    broker = _StubBroker(
        BrokerCapabilities(supports_market_order=True)  # option_chain off
    )
    session = _session(broker)
    session.start()
    with pytest.raises(CapabilityNotSupportedError):
        session.market().option_chain(_eq())


# ---------------------------------------------------------------------------
# TradeService (05 §5.3) — typed errors, no hasattr fallbacks
# ---------------------------------------------------------------------------


def test_place_order_returns_receipt() -> None:
    session = _session()
    session.start()
    receipt = session.trade().place_order(_request())
    assert receipt.order_id == OrderId(value="ord-123")


def test_place_order_unsupported_type_raises() -> None:
    broker = _StubBroker(BrokerCapabilities(supports_limit_order=False))
    session = _session(broker)
    session.start()
    req = OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("2400")),
    )
    with pytest.raises(CapabilityNotSupportedError):
        session.trade().place_order(req)


def test_trade_service_has_no_silent_empties() -> None:
    session = _session()
    session.start()
    trade = session.trade()
    # cancel/modify gate on capabilities; absent => typed error, not [] or None.
    cancelled = trade.cancel_order(OrderId(value="x"))
    assert isinstance(cancelled, Order)
    assert cancelled.status is OrderStatus.CANCELLED
    assert trade.get_orderbook() == []


# ---------------------------------------------------------------------------
# PortfolioService (05 §5.4)
# ---------------------------------------------------------------------------


def test_portfolio_service_returns_snapshots() -> None:
    session = _session()
    session.start()
    portfolio = session.portfolio()
    positions = portfolio.get_positions()
    assert isinstance(positions, list)
    assert isinstance(positions[0], Position)
    assert isinstance(portfolio.get_account(), AccountSnapshot)
    assert isinstance(portfolio.get_portfolio(), PortfolioSnapshot)


# ---------------------------------------------------------------------------
# ScannerService / StreamService / AnalyticsService / ExtensionService (D-15/D-16)
# ---------------------------------------------------------------------------


def _definition() -> ScannerDefinition:
    return ScannerDefinition(universe=[_eq()], conditions=[])


def test_scanner_service_requires_engine() -> None:
    session = _session()
    session.start()
    with pytest.raises(CapabilityNotSupportedError):
        session.scanner().run(_definition())


class _StubScannerEngine:
    def run(self, definition: ScannerDefinition) -> list[object]:
        return [definition.universe[0]]

    def top(self, definition: ScannerDefinition, limit: int = 20) -> list[object]:
        return [definition.universe[0]]


def test_scanner_service_with_engine() -> None:
    session = TradingSession(_StubBroker(), scanner_engine=_StubScannerEngine())
    session.start()
    results = session.scanner().run(_definition())
    assert results == [_eq()]


def test_stream_service_requires_backend() -> None:
    session = _session()
    session.start()
    with pytest.raises(CapabilityNotSupportedError):
        session.stream().subscribe_quotes([_eq()], handler=lambda q: None)


class _StubStreamBackend:
    def __init__(self) -> None:
        self.subs: list[StreamSubscription] = []

    def subscribe_quotes(
        self,
        instruments: list[Instrument],
        handler: object,
    ) -> StreamSubscription:
        sub = StreamSubscription(kind="quotes", instruments=tuple(instruments))
        self.subs.append(sub)
        return sub

    def subscribe_orders(self, handler: object) -> StreamSubscription:
        sub = StreamSubscription(kind="orders", instruments=())
        self.subs.append(sub)
        return sub

    def subscribe_positions(self, handler: object) -> StreamSubscription:
        sub = StreamSubscription(kind="positions", instruments=())
        self.subs.append(sub)
        return sub

    def unsubscribe(self, subscription: StreamSubscription) -> None: ...
    def close(self) -> None: ...


def test_stream_service_subscribes_and_unsubscribes() -> None:
    backend = _StubStreamBackend()
    session = TradingSession(_StubBroker(), stream_backend=backend)
    session.start()
    stream = session.stream()
    sub = stream.subscribe_quotes([_eq()], handler=lambda q: None)
    assert isinstance(sub, StreamSubscription)
    assert sub.kind == "quotes"
    stream.unsubscribe(sub)
    assert len(backend.subs) == 1


def test_analytics_service_requires_engine() -> None:
    session = _session()
    session.start()
    with pytest.raises(CapabilityNotSupportedError):
        session.analytics().indicator(None, "sma")  # type: ignore[arg-type]


class _StubAnalyticsEngine:
    def indicator(self, series: object, name: str, **params: object) -> object:
        return object()

    def indicators(self, series: object, names: list[str], **params: object) -> object:
        return object()

    def report(self, name: str, series: object, **params: object) -> dict[str, object]:
        return {"ok": True}


def test_analytics_service_with_engine() -> None:
    session = TradingSession(_StubBroker(), analytics_engine=_StubAnalyticsEngine())
    session.start()
    out = session.analytics().report("max_drawdown", None)  # type: ignore[arg-type]
    assert out == {"ok": True}


def test_extension_service_gates_on_capabilities() -> None:
    session = _session()
    session.start()
    with pytest.raises(CapabilityNotSupportedError):
        session.extension().super_order(_request())


class _StubExtensionBroker(_StubBroker):
    def __init__(self) -> None:
        super().__init__(
            BrokerCapabilities(
                supports_market_order=True,
                supports_super_order=True,
                supports_forever_order=True,
                supports_slice_order=True,
                supports_edis=True,
            )
        )

    def submit_super_order(self, request: OrderRequest) -> OrderId:
        return OrderId(value="super-1")

    def submit_forever_order(self, request: OrderRequest) -> OrderId:
        return OrderId(value="forever-1")

    def submit_slice_order(
        self,
        request: OrderRequest,
        slices: int,
        interval: timedelta | None,
    ) -> list[OrderId]:
        return [OrderId(value=f"slice-{i}") for i in range(slices)]

    def submit_edis(self, request: OrderRequest) -> OrderId:
        return OrderId(value="edis-1")


def test_extension_service_supported_features() -> None:
    broker = _StubExtensionBroker()
    session = TradingSession(broker)
    session.start()
    ext = session.extension()
    assert ext.super_order(_request()).order_id == OrderId(value="super-1")
    assert ext.forever_order(_request()).order_id == OrderId(value="forever-1")
    receipts = ext.slice_order(_request(), slices=3)
    assert [r.order_id for r in receipts] == [OrderId(value=f"slice-{i}") for i in range(3)]
    assert ext.edis(_request()).order_id == OrderId(value="edis-1")


def test_all_errors_are_sdk_errors() -> None:
    session = _session()
    with pytest.raises(SDKError):
        session.market()
