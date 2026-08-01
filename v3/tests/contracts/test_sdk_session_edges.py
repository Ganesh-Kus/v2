"""SDK session branch contract tests — closes the sdk/session.py gaps (D-8, D-14..D-17).

Covers the capability-loud edges not exercised by wsb/test_sdk_services.py:
fail-closed ``_broker_capabilities`` fallback, str order-id coercion, cancel/modify
capability gates, StreamService orders/positions + portfolio-stream gate,
AnalyticsService indicator/indicators, ScannerService.top, session close of the
stream backend, start-without-broker, and float-strike option factory.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tradex_v3.adapters.capabilities import BrokerCapabilities
from tradex_v3.domain import (
    Equity,
    Order,
    OrderId,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    Price,
    Quantity,
    TimeInForce,
)
from tradex_v3.domain.errors import CapabilityNotSupportedError, SessionStateError
from tradex_v3.sdk.session import TradingSession
from tradex_v3.sdk.streaming import StreamSubscription


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request() -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Quantity(value=Decimal("10")),
    )


def _order(order_id: OrderId | None = None) -> Order:
    return Order(
        order_id=order_id or OrderId(value="o-1"),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Quantity(value=Decimal("10")),
        price=None,
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.ACK,
    )


class _NoCapsBroker:
    """Structural broker with NO ``capabilities`` attribute -> fail-closed."""

    def connect(self) -> None: ...
    def close(self) -> None: ...

    def submit_order(self, request: OrderRequest) -> str:
        return "raw-str-order"


class _CapsBroker(_NoCapsBroker):
    def __init__(self, caps: BrokerCapabilities | None = None) -> None:
        self.capabilities = caps

    def submit_order(self, request: OrderRequest) -> OrderId | str:
        return OrderId(value="ord-1")

    def cancel_order(self, order_id: OrderId) -> Order:
        return _order(order_id)

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        return _order(order_id)


class _Scratch:
    pass


# ---------------------------------------------------------------------------
# Fail-closed capability resolution (_broker_capabilities)
# ---------------------------------------------------------------------------


def test_session_fail_closed_when_broker_has_no_capabilities() -> None:
    session = TradingSession(_NoCapsBroker())
    session.start()
    # Nothing is claimed -> option chain gate raises instead of guessing.
    with pytest.raises(CapabilityNotSupportedError):
        session.market().option_chain(_eq())


def test_session_fail_closed_when_capabilities_is_none() -> None:
    broker = _CapsBroker(caps=None)
    session = TradingSession(broker)
    session.start()
    with pytest.raises(CapabilityNotSupportedError):
        session.market().option_chain(_eq())


def test_str_order_id_is_coerced_to_order_id() -> None:
    class _StrOrderBroker:
        capabilities = BrokerCapabilities(supports_market_order=True)

        def connect(self) -> None: ...
        def close(self) -> None: ...

        def submit_order(self, request: OrderRequest) -> str:
            return "raw-str-order"

    session = TradingSession(_StrOrderBroker())
    session.start()
    receipt = session.trade().place_order(_request())
    assert receipt.order_id == OrderId(value="raw-str-order")
    assert receipt.order_id.value == "raw-str-order"


# ---------------------------------------------------------------------------
# TradeService — cancel/modify capability gates (D-14)
# ---------------------------------------------------------------------------


def test_cancel_order_requires_capability() -> None:
    broker = _CapsBroker(caps=BrokerCapabilities(supports_market_order=True))
    session = TradingSession(broker)
    session.start()
    with pytest.raises(CapabilityNotSupportedError):
        session.trade().cancel_order(OrderId(value="x"))


def test_modify_order_happy_path() -> None:
    broker = _CapsBroker(
        caps=BrokerCapabilities(supports_market_order=True, supports_modify=True)
    )
    session = TradingSession(broker)
    session.start()
    modified = session.trade().modify_order(OrderId(value="o-9"), _request())
    assert isinstance(modified, Order)
    assert modified.order_id == OrderId(value="o-9")


def test_modify_order_requires_capability() -> None:
    broker = _CapsBroker(caps=BrokerCapabilities(supports_market_order=True))
    session = TradingSession(broker)
    session.start()
    with pytest.raises(CapabilityNotSupportedError):
        session.trade().modify_order(OrderId(value="x"), _request())


def test_place_order_stop_requires_stop_capability() -> None:
    broker = _CapsBroker(
        caps=BrokerCapabilities(supports_market_order=True, supports_stop_order=False)
    )
    session = TradingSession(broker)
    session.start()
    req = OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.STOP,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("2400")),
        trigger_price=Price(value=Decimal("2450")),
    )
    with pytest.raises(CapabilityNotSupportedError):
        session.trade().place_order(req)


# ---------------------------------------------------------------------------
# StreamService — orders/positions + portfolio-stream gate (D-15)
# ---------------------------------------------------------------------------


class _Backend:
    def __init__(self) -> None:
        self.subs: list[StreamSubscription] = []
        self.closed = False

    def subscribe_quotes(
        self, instruments: list[Equity], handler: object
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
    def close(self) -> None:
        self.closed = True


def _stream_session(
    caps: BrokerCapabilities | None = None, backend: _Backend | None = None
) -> tuple[TradingSession, _Backend]:
    backend = backend or _Backend()
    broker = _CapsBroker(caps=caps or BrokerCapabilities(supports_market_order=True))
    session = TradingSession(broker, stream_backend=backend)
    session.start()
    return session, backend


def test_stream_subscribe_orders_happy() -> None:
    session, backend = _stream_session()
    sub = session.stream().subscribe_orders(handler=lambda o: None)
    assert sub.kind == "orders"
    assert len(backend.subs) == 1


def test_stream_subscribe_positions_requires_portfolio_capability() -> None:
    session, _ = _stream_session(
        caps=BrokerCapabilities(supports_market_order=True, supports_portfolio_stream=False)
    )
    with pytest.raises(CapabilityNotSupportedError):
        session.stream().subscribe_positions(handler=lambda p: None)


def test_stream_subscribe_positions_happy() -> None:
    caps = BrokerCapabilities(
        supports_market_order=True, supports_portfolio_stream=True
    )
    session, backend = _stream_session(caps=caps)
    sub = session.stream().subscribe_positions(handler=lambda p: None)
    assert sub.kind == "positions"
    assert len(backend.subs) == 1


def test_stream_close_delegates_to_backend() -> None:
    session, backend = _stream_session()
    session.stream().close()
    assert backend.closed is True


# ---------------------------------------------------------------------------
# AnalyticsService — indicator/indicators happy paths (D-15)
# ---------------------------------------------------------------------------


class _Engine:
    def indicator(self, series: object, name: str, **params: object) -> object:
        return object()

    def indicators(self, series: object, names: list[str], **params: object) -> object:
        return object()

    def report(self, name: str, series: object, **params: object) -> dict[str, object]:
        return {"ok": True}


def test_analytics_indicator_and_indicators_with_engine() -> None:
    broker = _CapsBroker(caps=BrokerCapabilities(supports_market_order=True))
    session = TradingSession(broker, analytics_engine=_Engine())
    session.start()
    out = session.analytics()
    assert out.indicator(None, "sma") is not None  # type: ignore[arg-type]
    assert out.indicators(None, ["sma"]) is not None  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# ScannerService — top() happy + gate (D-15)
# ---------------------------------------------------------------------------


class _ScannerEngine:
    def run(self, definition: object) -> list[object]:
        return []

    def top(self, definition: object, limit: int = 20) -> list[object]:
        return [_eq()]


def test_scanner_top_with_engine() -> None:
    broker = _CapsBroker(caps=BrokerCapabilities(supports_market_order=True))
    session = TradingSession(broker, scanner_engine=_ScannerEngine())
    session.start()
    assert session.scanner().top(_Scratch(), limit=5) == [_eq()]


# ---------------------------------------------------------------------------
# TradingSession — lifecycle edges (D-17)
# ---------------------------------------------------------------------------


def test_start_without_broker_raises() -> None:
    session = TradingSession(broker=None)
    with pytest.raises(SessionStateError):
        session.start()


def test_close_closes_stream_backend() -> None:
    backend = _Backend()
    broker = _CapsBroker(caps=BrokerCapabilities(supports_market_order=True))
    session = TradingSession(broker, stream_backend=backend)
    session.start()
    session.close()
    assert backend.closed is True
    assert session.state.value == "STOPPED"


def test_option_factory_accepts_float_strike() -> None:
    from tradex_v3.domain import Option

    session = TradingSession(_NoCapsBroker())
    opt = session.option("NFO", "NIFTY", expiry=date(2026, 7, 30), strike=25000.0, right="CE")
    assert isinstance(opt, Option)
    assert opt.strike == 25000.0
