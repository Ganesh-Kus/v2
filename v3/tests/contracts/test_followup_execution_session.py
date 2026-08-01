"""Follow-up contracts for execution and SDK-session residual branches."""

from __future__ import annotations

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
from tradex_v3.execution.engine import ExecutionEngine
from tradex_v3.sdk.session import TradingSession


def _equity() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request(order_type: OrderType = OrderType.LIMIT) -> OrderRequest:
    return OrderRequest(
        instrument=_equity(),
        side=OrderSide.BUY,
        order_type=order_type,
        quantity=Quantity(value=Decimal("1")),
        price=Price(value=Decimal("100")),
    )


class _FillSource:
    def __init__(self) -> None:
        self.submits = 0

    def submit(self, request: OrderRequest) -> Order:
        self.submits += 1
        return Order(
            order_id=OrderId(value="no-risk-1"),
            instrument=_equity(),
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Quantity(value=Decimal("1")),
            price=Price(value=Decimal("100")),
            time_in_force=TimeInForce.DAY,
            status=OrderStatus.ACK,
        )

    def cancel(self, order_id: OrderId) -> None:
        pass


def test_execution_engine_without_risk_manager_reaches_fill_source() -> None:
    fill = _FillSource()
    engine = ExecutionEngine(fill_source=fill, risk_manager=None)

    receipt = engine.submit(_request())

    assert fill.submits == 1
    assert receipt.status is OrderStatus.ACK


class _Broker:
    capabilities = BrokerCapabilities(supports_limit_order=True)

    def connect(self) -> None:
        pass

    def close(self) -> None:
        pass

    def submit_order(self, request: OrderRequest) -> OrderId:
        return OrderId(value="session-1")


def test_session_service_accessors_require_ready_state() -> None:
    session = TradingSession(_Broker())

    accessors = (
        session.market,
        session.trade,
        session.portfolio,
        session.scanner,
        session.stream,
        session.analytics,
        session.extension,
    )
    for accessor in accessors:
        with pytest.raises(SessionStateError):
            accessor()


def test_session_accessor_after_close_is_not_ready() -> None:
    session = TradingSession(_Broker())
    session.start()
    session.close()

    with pytest.raises(SessionStateError):
        session.market()


# Keep the typed capability failure contract visible alongside the miss branch.
def test_known_unsupported_order_type_remains_capability_loud() -> None:
    broker = _Broker()
    session = TradingSession(broker)
    session.start()
    request = _request(order_type=OrderType.MARKET)

    with pytest.raises(CapabilityNotSupportedError):
        session.trade().place_order(request)
