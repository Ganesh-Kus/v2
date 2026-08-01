"""Fill-source edge-branch contract tests (F12, D-18).

Closes the coverage gap in ``execution/fill_sources.py`` (was 76%): gateway
returning an ``Order`` directly, ``place_order``-named gateway, missing-method
TypeError, gateway cancel paths, BrokerFillSource Order-return + no-adapter
ValueError, and ReplayFillSource str-key recording.
"""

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
)


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request(correlation_id: CorrelationId | None = None) -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        correlation_id=correlation_id,
    )


def _ack(order_id: str = "ack-1") -> Order:
    return Order(
        order_id=OrderId(value=order_id),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.ACK,
    )


# ---------------------------------------------------------------------------
# PaperFillSource — gateway edge cases
# ---------------------------------------------------------------------------


class _OrderReturningGateway:
    def submit_order(self, request: OrderRequest) -> Order:
        return _ack("gw-order")


def test_paper_source_returns_order_directly() -> None:
    source = PaperFillSource(gateway=_OrderReturningGateway())
    order = source.submit(_request())
    assert order.order_id.value == "gw-order"
    assert order.status is OrderStatus.ACK


class _PlaceOrderGateway:
    def __init__(self) -> None:
        self.placed: list[OrderRequest] = []

    def place_order(self, request: OrderRequest) -> OrderId:
        self.placed.append(request)
        return OrderId(value="gw-place")

    def get_order(self, order_id: OrderId) -> Order:
        return _ack(order_id.value)


def test_paper_source_uses_place_order_fallback() -> None:
    gateway = _PlaceOrderGateway()
    source = PaperFillSource(gateway=gateway)
    order = source.submit(_request())
    assert gateway.placed == [_request()]
    assert order.order_id.value == "gw-place"


class _NoMethodsGateway:
    pass


def test_paper_source_missing_methods_raises_type_error() -> None:
    source = PaperFillSource(gateway=_NoMethodsGateway())
    with pytest.raises(TypeError):
        source.submit(_request())


class _CancelGateway:
    def __init__(self) -> None:
        self.cancelled: list[OrderId] = []

    def cancel_order(self, order_id: OrderId) -> Order:
        self.cancelled.append(order_id)
        return _ack(order_id.value)


def test_paper_source_cancel_with_gateway() -> None:
    gateway = _CancelGateway()
    source = PaperFillSource(gateway=gateway)
    source.cancel(OrderId(value="o-1"))
    assert gateway.cancelled == [OrderId(value="o-1")]


def test_paper_source_cancel_without_gateway_is_noop() -> None:
    PaperFillSource().cancel(OrderId(value="o-1"))  # must not raise


# ---------------------------------------------------------------------------
# BrokerFillSource — Order return, cancel, missing adapter
# ---------------------------------------------------------------------------


class _OrderReturningAdapter:
    def submit_order(self, request: OrderRequest) -> Order:
        return _ack("live-order")


def test_broker_source_returns_order_directly() -> None:
    source = BrokerFillSource(_OrderReturningAdapter())
    order = source.submit(_request())
    assert order.order_id.value == "live-order"
    assert order.status is OrderStatus.ACK


class _CancelAdapter:
    def __init__(self) -> None:
        self.cancelled: list[OrderId] = []

    def cancel_order(self, order_id: OrderId) -> Order:
        self.cancelled.append(order_id)
        return _ack(order_id.value)


def test_broker_source_cancel_delegates() -> None:
    adapter = _CancelAdapter()
    source = BrokerFillSource(adapter=adapter)
    source.cancel(OrderId(value="o-2"))
    assert adapter.cancelled == [OrderId(value="o-2")]


def test_broker_source_without_adapter_raises() -> None:
    source = BrokerFillSource()
    with pytest.raises(ValueError):
        source.submit(_request())
    with pytest.raises(ValueError):
        source.cancel(OrderId(value="o-3"))


# ---------------------------------------------------------------------------
# ReplayFillSource — str-key recording
# ---------------------------------------------------------------------------


def test_replay_source_record_with_str_key() -> None:
    source = ReplayFillSource()
    source.record("corr-str", _ack("r-1"))
    order = source.submit(_request(correlation_id=CorrelationId(value="corr-str")))
    assert order.order_id.value == "r-1"


def test_replay_source_from_mapping() -> None:
    corr = CorrelationId(value="00000000-0000-0000-0000-000000000042")
    source = ReplayFillSource(recorded_fills={corr: _ack("r-2")})
    order = source.submit(_request(correlation_id=corr))
    assert order.order_id.value == "r-2"
