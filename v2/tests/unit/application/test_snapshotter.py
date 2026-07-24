"""Snapshotter: save/load round trip, start/stop thread lifecycle."""

import time
from datetime import UTC, datetime
from decimal import Decimal

from application.oms.snapshotter import Snapshotter
from application.oms.trading_cache import TradingCache
from domain.entities import Order, Position, Quote
from domain.enums import OrderSide, OrderStatus, OrderType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, Money, OrderId, Price, Quantity


def _order(order_id: str) -> Order:
    from uuid import uuid4

    return Order(
        order_id=OrderId(value=order_id),
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("2500.50")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.PENDING,
        correlation_id=CorrelationId(value=uuid4()),
    )


def _position() -> Position:
    return Position(
        instrument_id=InstrumentId.parse("NFO:NIFTY:20260730:25000:CE"),
        quantity=Quantity(value=Decimal("50")),
        avg_price=Price(value=Decimal("120.25")),
        realized_pnl=Money(amount=Decimal("100.00"), currency="INR"),
        unrealized_pnl=Money(amount=Decimal("-25.50"), currency="INR"),
    )


def _quote() -> Quote:
    return Quote(
        instrument_id=InstrumentId.parse("NSE:TCS"),
        bid=Price(value=Decimal("3500.00")),
        ask=Price(value=Decimal("3500.50")),
        bid_size=Quantity(value=Decimal("10")),
        ask_size=Quantity(value=Decimal("12")),
        timestamp=datetime(2024, 1, 2, 9, 15, tzinfo=UTC),
    )


def test_save_writes_a_file(tmp_path) -> None:
    cache = TradingCache()
    cache.set_order(_order("ORD-1"))
    snap = Snapshotter(cache, tmp_path)

    out = snap.save()

    assert out.exists()
    assert out.parent == tmp_path


def test_load_restores_orders_positions_quotes_round_trip(tmp_path) -> None:
    cache = TradingCache()
    order = _order("ORD-1")
    position = _position()
    quote = _quote()
    cache.set_order(order)
    cache.set_position(position)
    cache.set_quote(quote)
    snap = Snapshotter(cache, tmp_path)
    snap.save()

    fresh = TradingCache()
    fresh_snap = Snapshotter(fresh, tmp_path)
    restored = fresh_snap.load()

    assert restored is True
    got_order = fresh.get_order("ORD-1")
    assert got_order == order
    got_position = fresh.get_position(position.instrument_id)
    assert got_position == position
    got_quote = fresh.get_quote(quote.instrument_id)
    assert got_quote == quote


def test_load_with_no_snapshot_returns_false(tmp_path) -> None:
    cache = TradingCache()
    snap = Snapshotter(cache, tmp_path)

    assert snap.load() is False


def test_load_picks_latest_snapshot(tmp_path) -> None:
    cache = TradingCache()
    snap = Snapshotter(cache, tmp_path)
    cache.set_order(_order("ORD-1"))
    snap.save()
    cache.set_order(_order("ORD-2"))
    snap.save()

    fresh = TradingCache()
    Snapshotter(fresh, tmp_path).load()

    assert fresh.get_order("ORD-1") is not None
    assert fresh.get_order("ORD-2") is not None


def test_start_stop_does_not_hang_or_leak_thread(tmp_path) -> None:
    cache = TradingCache()
    snap = Snapshotter(cache, tmp_path, interval_seconds=0.05)

    snap.start()
    assert snap._thread is not None
    assert snap._thread.is_alive()
    worker = snap._thread

    time.sleep(0.2)  # let at least one interval tick fire a save
    snap.stop(timeout_seconds=2.0)

    assert snap._thread is None
    assert not worker.is_alive()
    # At least one periodic save should have fired during the run.
    assert list(tmp_path.glob("snapshot_*.json"))
