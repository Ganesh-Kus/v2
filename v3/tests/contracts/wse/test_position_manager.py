"""WS-E contract tests: PositionManager weighted-average + realized PnL (F13, D-18)."""

from __future__ import annotations

from decimal import Decimal

from tradex_v3.domain import (
    Equity,
    Fill,
    OrderId,
    OrderSide,
    Price,
    Quantity,
)
from tradex_v3.execution.position_manager import PositionManager
from tradex_v3.execution.trading_cache import TradingCache


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _fill(order_id: str, side: OrderSide, qty: int, price: int) -> Fill:
    return Fill(
        order_id=OrderId(value=order_id),
        instrument=_eq(),
        side=side,
        quantity=Quantity(value=Decimal(qty)),
        price=Price(value=Decimal(price)),
    )


def _manager() -> tuple[PositionManager, TradingCache]:
    cache = TradingCache()
    return PositionManager(cache), cache


def test_open_long_weighted_average() -> None:
    pm, _cache = _manager()
    pm.apply_fill(_fill("f1", OrderSide.BUY, 10, 100))
    pm.apply_fill(_fill("f2", OrderSide.BUY, 10, 120))
    pos = pm.get_position(_eq())
    assert pos.quantity.value == 20
    assert pos.avg_price.value == 110
    assert pos.realized_pnl.amount == 0


def test_reduce_realizes_pnl() -> None:
    pm, _cache = _manager()
    pm.apply_fill(_fill("f1", OrderSide.BUY, 10, 100))
    pos = pm.apply_fill(_fill("f2", OrderSide.SELL, 4, 130))
    assert pos.quantity.value == 6
    assert pos.avg_price.value == 100
    assert pos.realized_pnl.amount == (130 - 100) * 4


def test_close_flat_zeroes_average() -> None:
    pm, _cache = _manager()
    pm.apply_fill(_fill("f1", OrderSide.BUY, 10, 100))
    pos = pm.apply_fill(_fill("f2", OrderSide.SELL, 10, 120))
    assert pos.quantity.value == 0
    assert pos.avg_price.value == 0
    assert pos.realized_pnl.amount == (120 - 100) * 10


def test_flip_leftover_opens_at_trade_price() -> None:
    pm, _cache = _manager()
    pm.apply_fill(_fill("f1", OrderSide.BUY, 10, 100))
    pos = pm.apply_fill(_fill("f2", OrderSide.SELL, 15, 110))
    assert pos.quantity.value == -5
    assert pos.avg_price.value == 110
    assert pos.realized_pnl.amount == (110 - 100) * 10


def test_short_open_and_reduce() -> None:
    pm, _cache = _manager()
    pm.apply_fill(_fill("f1", OrderSide.SELL, 5, 100))
    pos = pm.apply_fill(_fill("f2", OrderSide.BUY, 3, 90))
    assert pos.quantity.value == -2
    assert pos.avg_price.value == 100
    assert pos.realized_pnl.amount == (100 - 90) * 3


def test_apply_from_filled_order() -> None:
    pm, cache = _manager()
    from tradex_v3.domain import Order, OrderStatus, OrderType, TimeInForce

    order = Order(
        order_id=OrderId(value="o-1"),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.FILLED,
        filled_quantity=Quantity(value=Decimal("10")),
    )
    pos = pm.apply(order)
    assert pos.quantity.value == 10
    assert pos.avg_price.value == 100
    assert cache.get_position(_eq()).quantity.value == 10
