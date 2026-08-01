"""WS-E contract tests: TradingCache (F13, D-18)."""

from __future__ import annotations

from decimal import Decimal

from tradex_v3.domain import (
    Equity,
    InstrumentId,
    Money,
    Order,
    OrderId,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    Price,
    Quantity,
    TimeInForce,
)
from tradex_v3.execution.trading_cache import TradingCache


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _order(order_id: str = "o-1", status: OrderStatus = OrderStatus.PENDING) -> Order:
    return Order(
        order_id=OrderId(value=order_id),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        status=status,
    )


def _position() -> Position:
    return Position(
        instrument=_eq(),
        quantity=Quantity(value=Decimal("10")),
        avg_price=Price(value=Decimal("100")),
        realized_pnl=Money(amount=Decimal("0"), currency="INR"),
        unrealized_pnl=Money(amount=Decimal("0"), currency="INR"),
    )


def test_order_set_get_by_id_and_str() -> None:
    cache = TradingCache()
    cache.set_order(_order("o-1"))
    assert cache.get_order(OrderId(value="o-1")) is not None
    assert cache.get_order("o-1") is not None
    assert cache.get_order("missing") is None


def test_all_orders_returns_insertion_set() -> None:
    cache = TradingCache()
    cache.set_order(_order("o-1"))
    cache.set_order(_order("o-2"))
    assert {o.order_id.value for o in cache.all_orders()} == {"o-1", "o-2"}


def test_position_keyed_by_instrument_or_id() -> None:
    cache = TradingCache()
    cache.set_position(_position())
    assert cache.get_position(_eq()).quantity.value == 10
    iid = InstrumentId.equity("NSE", "RELIANCE")
    assert cache.get_position(iid).avg_price.value == 100
    assert cache.get_position(InstrumentId.equity("NSE", "TCS")) is None


def test_snapshot_restore_round_trip() -> None:
    cache = TradingCache()
    cache.set_order(_order("o-1"))
    cache.set_position(_position())
    snap = cache.snapshot()
    assert {"orders", "positions", "quotes"} <= set(snap)

    fresh = TradingCache()
    fresh.restore(snap)
    assert fresh.get_order("o-1") == _order("o-1")
    assert fresh.get_position(_eq()).quantity.value == 10
