"""WS-E contract tests: fill sources (F12, D-18)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradex_v3.domain import (
    CorrelationId,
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
from tradex_v3.execution.fill_sources import (
    BrokerFillSource,
    PaperFillSource,
    ReplayFillSource,
    SimulatedFillSource,
)


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request(
    order_type: OrderType = OrderType.LIMIT,
    price: Price | None = None,
    correlation_id: CorrelationId | None = None,
) -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=order_type,
        quantity=Quantity(value=Decimal("10")),
        price=price,
        correlation_id=correlation_id,
    )


def test_simulated_fills_at_limit_price() -> None:
    source = SimulatedFillSource()
    order = source.submit(_request(price=Price(value=Decimal("100"))))
    assert order.status is OrderStatus.FILLED
    assert order.filled_quantity.value == 10
    assert order.price.value == 100


def test_simulated_market_without_price_raises() -> None:
    source = SimulatedFillSource()
    with pytest.raises(ValueError):
        source.submit(_request(order_type=OrderType.MARKET, price=None))


def test_simulated_market_with_injected_fill_price() -> None:
    source = SimulatedFillSource(fill_price=Price(value=Decimal("2500")))
    order = source.submit(_request(order_type=OrderType.MARKET, price=None))
    assert order.status is OrderStatus.FILLED
    assert order.price.value == 2500


class _PaperGateway:
    def __init__(self) -> None:
        self.placed: list[OrderRequest] = []

    def submit_order(self, request: OrderRequest) -> OrderId:
        self.placed.append(request)
        return OrderId(value="gw-1")

    def get_order(self, order_id: OrderId) -> Order:
        return Order(
            order_id=order_id,
            instrument=_eq(),
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Quantity(value=Decimal("10")),
            price=Price(value=Decimal("100")),
            time_in_force=TimeInForce.DAY,
            status=OrderStatus.ACK,
        )


def test_paper_source_delegates_to_gateway() -> None:
    gateway = _PaperGateway()
    source = PaperFillSource(gateway=gateway)
    order = source.submit(_request())
    assert gateway.placed == [_request()]
    assert order.status is OrderStatus.ACK


def test_paper_source_without_gateway_simulates() -> None:
    source = PaperFillSource()
    order = source.submit(_request(price=Price(value=Decimal("100"))))
    assert order.status is OrderStatus.FILLED
    assert order.price.value == 100


class _BrokerAdapter:
    def __init__(self) -> None:
        self.submitted: list[OrderRequest] = []

    def submit_order(self, request: OrderRequest) -> OrderId:
        self.submitted.append(request)
        return OrderId(value="live-1")

    def get_order(self, order_id: OrderId) -> Order:
        return Order(
            order_id=order_id,
            instrument=_eq(),
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Quantity(value=Decimal("10")),
            price=Price(value=Decimal("100")),
            time_in_force=TimeInForce.DAY,
            status=OrderStatus.ACK,
        )


def test_broker_source_never_invents_filled() -> None:
    adapter = _BrokerAdapter()
    source = BrokerFillSource(adapter=adapter)
    order = source.submit(_request())
    assert order.status is OrderStatus.ACK  # ack only, no invented FILLED
    assert order.price is None  # live ACK does not imply an execution price


class _AckOnlyAdapter:
    """Broker adapter without get_order — the source must build an ACK shell."""

    def submit_order(self, request: OrderRequest) -> OrderId:
        return OrderId(value="live-1")


def test_broker_source_without_get_order_returns_ack_shell() -> None:
    source = BrokerFillSource(_AckOnlyAdapter())
    order = source.submit(_request())
    assert order.status is OrderStatus.ACK
    assert order.order_id.value == "live-1"


def test_replay_source_keyed_by_correlation_id() -> None:
    corr = CorrelationId(value="00000000-0000-0000-0000-000000000001")
    source = ReplayFillSource()
    source.record(corr, _ack_order())
    order = source.submit(_request(correlation_id=corr))
    assert order.status is OrderStatus.ACK
    with pytest.raises(KeyError):
        source.submit(_request())


def _ack_order() -> Order:
    return Order(
        order_id=OrderId(value="r-1"),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.ACK,
    )
