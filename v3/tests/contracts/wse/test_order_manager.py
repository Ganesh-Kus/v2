"""WS-E contract tests: OrderManager over the frozen v3 state machine (F13, D-18)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradex_v3.domain import (
    Equity,
    Order,
    OrderId,
    OrderSide,
    OrderStatus,
    OrderType,
    Price,
    Quantity,
    TimeInForce,
)
from tradex_v3.domain.errors import OrderRejectedError
from tradex_v3.execution.order_manager import OrderManager
from tradex_v3.execution.trading_cache import TradingCache


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _manager() -> tuple[OrderManager, TradingCache]:
    cache = TradingCache()
    return OrderManager(cache), cache


def _create(manager: OrderManager, order_id: str = "o-1") -> Order:
    return manager.create_pending(
        order_id=OrderId(value=order_id),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
    )


def test_create_pending_stores_pending_order() -> None:
    manager, cache = _manager()
    order = _create(manager)
    assert order.status is OrderStatus.PENDING
    assert manager.get_order(OrderId(value="o-1")) is order
    assert cache.get_order("o-1") is order


def test_get_missing_order_raises_key_error() -> None:
    manager, _cache = _manager()
    with pytest.raises(KeyError):
        manager.get_order(OrderId(value="nope"))


def test_apply_ack_transitions_pending_to_ack() -> None:
    manager, cache = _manager()
    _create(manager)
    order = manager.apply_ack(OrderId(value="o-1"))
    assert order.status is OrderStatus.ACK
    assert cache.get_order("o-1").status is OrderStatus.ACK


def test_apply_fill_partial_then_full() -> None:
    manager, _cache = _manager()
    _create(manager)
    manager.apply_ack(OrderId(value="o-1"))
    partial = manager.apply_fill(OrderId(value="o-1"), Quantity(value=Decimal("4")))
    assert partial.status is OrderStatus.PARTIALLY_FILLED
    assert partial.filled_quantity.value == 4
    filled = manager.apply_fill(OrderId(value="o-1"), Quantity(value=Decimal("6")))
    assert filled.status is OrderStatus.FILLED
    assert filled.filled_quantity.value == 10


def test_apply_fill_overfill_raises() -> None:
    manager, _cache = _manager()
    _create(manager)
    manager.apply_ack(OrderId(value="o-1"))
    with pytest.raises(OrderRejectedError):
        manager.apply_fill(OrderId(value="o-1"), Quantity(value=Decimal("11")))


def test_apply_fill_without_ack_raises_typed_error() -> None:
    # PENDING -> FILLED is illegal in the v3 machine; the caller must ACK first.
    manager, _cache = _manager()
    _create(manager)
    with pytest.raises(OrderRejectedError):
        manager.apply_fill(OrderId(value="o-1"), Quantity(value=Decimal("5")))


def test_cancel_reject_unknown() -> None:
    manager, _cache = _manager()
    _create(manager)
    assert manager.apply_cancel(OrderId(value="o-1")).status is OrderStatus.CANCELLED

    _create(manager, "o-2")
    assert manager.apply_reject(OrderId(value="o-2")).status is OrderStatus.REJECTED

    _create(manager, "o-3")
    assert manager.apply_unknown(OrderId(value="o-3")).status is OrderStatus.UNKNOWN


def test_terminal_status_cannot_transition() -> None:
    manager, _cache = _manager()
    _create(manager)
    manager.apply_cancel(OrderId(value="o-1"))
    with pytest.raises(OrderRejectedError):
        manager.apply_fill(OrderId(value="o-1"), Quantity(value=Decimal("1")))
