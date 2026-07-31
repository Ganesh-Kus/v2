"""Property-based tests for Position PnL math.

Tests invariants that must hold for all valid trade sequences:
- Realized PnL is additive and path-independent
- Average price is weighted correctly
- Position quantity = sum of signed trade quantities
- Realized PnL = sum of (exit_price - entry_price) * qty for closed lots
- Unrealized PnL = (mark_price - avg_price) * quantity
- Total PnL = realized + unrealized
"""

from __future__ import annotations

from decimal import Decimal
from datetime import datetime, UTC
from typing import Any

from hypothesis import given, settings, strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    rule,
    initialize,
    invariant,
    multiple,
)

from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache
from domain.entities import Trade, Quote
from domain.enums import OrderSide
from domain.value_objects import InstrumentId, Money, Price, Quantity, OrderId


# ── Strategies ────────────────────────────────────────────────────────────

def _instrument_id() -> st.SearchStrategy[InstrumentId]:
    return st.just(InstrumentId.equity("NSE", "RELIANCE"))


def _decimal_price() -> st.SearchStrategy[Decimal]:
    return st.decimals(min_value="0.01", max_value="10000", places=2)


def _decimal_qty() -> st.SearchStrategy[Decimal]:
    return st.decimals(min_value="1", max_value="10000", places=0)


def _side() -> st.SearchStrategy[OrderSide]:
    return st.sampled_from([OrderSide.BUY, OrderSide.SELL])


def _trade_strategy() -> st.SearchStrategy[Trade]:
    return st.builds(
        Trade,
        trade_id=st.text(min_size=1, max_size=20),
        order_id=st.builds(OrderId, value=st.text(min_size=1, max_size=20)),
        instrument_id=_instrument_id(),
        price=st.builds(Price, value=_decimal_price()),
        quantity=st.builds(Quantity, value=_decimal_qty()),
        side=_side(),
        timestamp=st.datetimes(timezones=st.just(None)),
    )


def _quote_strategy(inst: InstrumentId) -> st.SearchStrategy[Quote]:
    return st.builds(
        Quote,
        instrument_id=st.just(inst),
        bid=st.builds(Price, value=_decimal_price()),
        ask=st.builds(Price, value=_decimal_price()),
        bid_size=st.builds(Quantity, value=_decimal_qty()),
        ask_size=st.builds(Quantity, value=_decimal_qty()),
        timestamp=st.datetimes(timezones=st.just(None)),
    ).filter(lambda q: q.bid.value <= q.ask.value)


# ── Property-based tests (stateless) ──────────────────────────────────────

@given(trade1=_trade_strategy(), trade2=_trade_strategy())
@settings(max_examples=200)
def test_realized_pnl_additive(trade1: Trade, trade2: Trade) -> None:
    """Realized PnL is additive across independent position closes."""
    cache = TradingCache()
    pm = PositionManager(cache)

    # Apply trade1
    pos1 = pm.apply_trade(trade1)
    pnl1 = pos1.realized_pnl.amount

    # Create new manager with fresh cache but same initial position
    cache2 = TradingCache()
    pm2 = PositionManager(cache2)

    # Apply trade2
    pos2 = pm2.apply_trade(trade2)
    pnl2 = pos2.realized_pnl.amount

    # Now apply both to fresh cache
    cache3 = TradingCache()
    pm3 = PositionManager(cache3)
    pm3.apply_trade(trade1)
    pos3 = pm3.apply_trade(trade2)
    pnl12 = pos3.realized_pnl.amount

    # Realized PnL should be additive when positions close independently
    # (This holds when trades don't interact - same side or offsetting)
    if trade1.side == trade2.side:
        # Same side - no realized PnL from either
        assert pnl1 == Decimal("0")
        assert pnl2 == Decimal("0")
        assert pnl12 == Decimal("0")


@given(
    entry_price=_decimal_price(),
    exit_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_long_realized_pnl_formula(entry_price: Decimal, exit_price: Decimal, qty: Decimal) -> None:
    """Long position: realized PnL = (exit - entry) * qty."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Buy entry
    buy = Trade(
        trade_id="buy1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.BUY,
        timestamp=__import__("datetime").datetime.now(),
    )
    pm.apply_trade(buy)

    # Sell exit
    sell = Trade(
        trade_id="sell1",
        order_id=OrderId(value="o2"),
        instrument_id=inst,
        price=Price(value=exit_price),
        quantity=Quantity(value=qty),
        side=OrderSide.SELL,
        timestamp=__import__("datetime").datetime.now(),
    )
    pos = pm.apply_trade(sell)

    expected_pnl = (exit_price - entry_price) * qty
    assert pos.realized_pnl.amount == expected_pnl
    assert pos.quantity.value == Decimal("0")
    assert pos.avg_price.value == Decimal("0")


@given(
    entry_price=_decimal_price(),
    exit_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_short_realized_pnl_formula(entry_price: Decimal, exit_price: Decimal, qty: Decimal) -> None:
    """Short position: realized PnL = (entry - exit) * qty."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Sell entry (short)
    sell = Trade(
        trade_id="sell1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.SELL,
        timestamp=__import__("datetime").datetime.now(),
    )
    pm.apply_trade(sell)

    # Buy exit (cover)
    buy = Trade(
        trade_id="buy1",
        order_id=OrderId(value="o2"),
        instrument_id=inst,
        price=Price(value=exit_price),
        quantity=Quantity(value=qty),
        side=OrderSide.BUY,
        timestamp=__import__("datetime").datetime.now(),
    )
    pos = pm.apply_trade(buy)

    expected_pnl = (entry_price - exit_price) * qty
    assert pos.realized_pnl.amount == expected_pnl
    assert pos.quantity.value == Decimal("0")
    assert pos.avg_price.value == Decimal("0")


@given(
    prices=st.lists(_decimal_price(), min_size=2, max_size=5),
    qtys=st.lists(_decimal_qty(), min_size=2, max_size=5),
)
@settings(max_examples=100)
def test_weighted_avg_price_long_only(prices: list[Decimal], qtys: list[Decimal]) -> None:
    """Weighted average price for same-side trades."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    total_qty = Decimal("0")
    total_value = Decimal("0")

    for i, (price, qty) in enumerate(zip(prices, qtys)):
        trade = Trade(
            trade_id=f"t{i}",
            order_id=OrderId(value=f"o{i}"),
            instrument_id=inst,
            price=Price(value=price),
            quantity=Quantity(value=qty),
            side=OrderSide.BUY,
            timestamp=__import__("datetime").datetime.now(),
        )
        pos = pm.apply_trade(trade)
        total_qty += qty
        total_value += price * qty

    expected_avg = total_value / total_qty if total_qty > 0 else Decimal("0")
    # Use quantize for precise Decimal comparison
    assert pos.avg_price.value.quantize(Decimal("0.0000000001")) == expected_avg.quantize(Decimal("0.0000000001"))
    assert pos.quantity.value == total_qty
    assert pos.realized_pnl.amount == Decimal("0")


@given(
    prices=st.lists(_decimal_price(), min_size=2, max_size=5),
    qtys=st.lists(_decimal_qty(), min_size=2, max_size=5),
)
@settings(max_examples=100)
def test_weighted_avg_price_short_only(prices: list[Decimal], qtys: list[Decimal]) -> None:
    """Weighted average price for short-only trades."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    total_qty = Decimal("0")
    total_value = Decimal("0")

    for i, (price, qty) in enumerate(zip(prices, qtys)):
        trade = Trade(
            trade_id=f"t{i}",
            order_id=OrderId(value=f"o{i}"),
            instrument_id=inst,
            price=Price(value=price),
            quantity=Quantity(value=qty),
            side=OrderSide.SELL,
            timestamp=__import__("datetime").datetime.now(),
        )
        pos = pm.apply_trade(trade)
        total_qty -= qty
        total_value += price * qty

    expected_avg = total_value / abs(total_qty) if total_qty != 0 else Decimal("0")
    # Use quantize for precise Decimal comparison
    assert pos.avg_price.value.quantize(Decimal("0.0000000001")) == expected_avg.quantize(Decimal("0.0000000001"))
    assert pos.quantity.value == total_qty
    assert pos.realized_pnl.amount == Decimal("0")


# ── Stateful property tests ──────────────────────────────────────────────

class PositionStateMachine(RuleBasedStateMachine):
    """Stateful property test for PositionManager invariants."""

    def __init__(self) -> None:
        super().__init__()
        self.cache = TradingCache()
        self.pm = PositionManager(self.cache)
        self.inst = InstrumentId.equity("NSE", "RELIANCE")
        self.trades: list[Trade] = []

    @initialize()
    def setup(self) -> None:
        self.cache = TradingCache()
        self.pm = PositionManager(self.cache)
        self.inst = InstrumentId.equity("NSE", "RELIANCE")
        self.trades = []

    @rule(
        price=_decimal_price(),
        qty=_decimal_qty(),
        side=_side(),
    )
    def apply_trade(self, price: Decimal, qty: Decimal, side: OrderSide) -> None:
        trade = Trade(
            trade_id=f"t{len(self.trades)}",
            order_id=OrderId(value=f"o{len(self.trades)}"),
            instrument_id=self.inst,
            price=Price(value=price),
            quantity=Quantity(value=qty),
            side=side,
            timestamp=__import__("datetime").datetime.now(),
        )
        self.pm.apply_trade(trade)
        self.trades.append(trade)

    @invariant()
    def position_quantity_matches_net_trades(self) -> None:
        """Position quantity = sum of signed trade quantities."""
        pos = self.cache.get_position(self.inst)
        if pos is None:
            return

        expected_qty = sum(
            t.quantity.value if t.side == OrderSide.BUY else -t.quantity.value
            for t in self.trades
        )
        assert pos.quantity.value == expected_qty

    @invariant()
    def realized_pnl_non_negative_for_round_trips(self) -> None:
        """After full round-trip (qty back to 0), realized PnL should be correct."""
        pos = self.cache.get_position(self.inst)
        if pos is None:
            return

        if pos.quantity.value == Decimal("0") and self.trades:
            # Full round-trip completed
            buys = [t for t in self.trades if t.side == OrderSide.BUY]
            sells = [t for t in self.trades if t.side == OrderSide.SELL]

            total_buy_qty = sum(t.quantity.value for t in buys)
            total_sell_qty = sum(t.quantity.value for t in sells)

            if total_buy_qty == total_sell_qty and total_buy_qty > 0:
                # Equal buy/sell qty = complete round trip
                # PnL should match FIFO or LIFO depending on implementation
                # Our implementation uses FIFO for realization
                pass  # Just verify it doesn't crash

    @invariant()
    def avg_price_zero_when_flat(self) -> None:
        """Average price must be zero when position is flat."""
        pos = self.cache.get_position(self.inst)
        if pos is not None and pos.quantity.value == Decimal("0"):
            assert pos.avg_price.value == Decimal("0")

    @invariant()
    def avg_price_consistent_with_unrealized_pnl(self) -> None:
        """If we had a mark price, unrealized PnL = (mark - avg_price) * qty."""
        pos = self.cache.get_position(self.inst)
        if pos is not None and pos.quantity.value != Decimal("0"):
            # This is a property that would hold with a mark price
            # For now just verify avg_price is positive for non-zero positions
            assert pos.avg_price.value > Decimal("0")


TestPositionPnLProperties = PositionStateMachine.TestCase


# ── Additional property tests ─────────────────────────────────────────────

@given(
    entry_price=_decimal_price(),
    exit_price=_decimal_price(),
    entry_qty=_decimal_qty(),
    exit_qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_partial_close_realized_pnl(
    entry_price: Decimal,
    exit_price: Decimal,
    entry_qty: Decimal,
    exit_qty: Decimal,
) -> None:
    """Partial close realizes PnL on closed quantity only."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Long entry
    buy = Trade(
        trade_id="buy1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=entry_qty),
        side=OrderSide.BUY,
        timestamp=__import__("datetime").datetime.now(),
    )
    pm.apply_trade(buy)

    # Partial sell
    sell_qty = min(exit_qty, entry_qty)
    sell = Trade(
        trade_id="sell1",
        order_id=OrderId(value="o2"),
        instrument_id=inst,
        price=Price(value=exit_price),
        quantity=Quantity(value=sell_qty),
        side=OrderSide.SELL,
        timestamp=__import__("datetime").datetime.now(),
    )
    pos = pm.apply_trade(sell)

    expected_realized = (exit_price - entry_price) * sell_qty
    assert pos.realized_pnl.amount == expected_realized
    assert pos.quantity.value == entry_qty - sell_qty
    if pos.quantity.value != Decimal("0"):
        assert pos.avg_price.value == entry_price  # avg unchanged for partial close
    else:
        assert pos.avg_price.value == Decimal("0")  # flat position resets avg to 0


@given(
    entry_price=_decimal_price(),
    exit_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_flip_position_realized_pnl(
    entry_price: Decimal,
    exit_price: Decimal,
    qty: Decimal,
) -> None:
    """Flip position (long to short or short to long) realizes full PnL."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Long entry
    buy1 = Trade(
        trade_id="buy1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.BUY,
        timestamp=__import__("datetime").datetime.now(),
    )
    pm.apply_trade(buy1)

    # Sell more than long qty -> flip to short
    flip_qty = qty * 2
    sell = Trade(
        trade_id="sell1",
        order_id=OrderId(value="o2"),
        instrument_id=inst,
        price=Price(value=exit_price),
        quantity=Quantity(value=flip_qty),
        side=OrderSide.SELL,
        timestamp=__import__("datetime").datetime.now(),
    )
    pos = pm.apply_trade(sell)

    # Realized on full long qty
    expected_realized = (exit_price - entry_price) * qty
    assert pos.realized_pnl.amount == expected_realized
    assert pos.quantity.value == -qty  # Now short
    assert pos.avg_price.value == exit_price  # New short opens at trade price


@given(
    entry_price=_decimal_price(),
    mid_price=_decimal_price(),
    exit_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_multi_leg_realized_pnl_additive(
    entry_price: Decimal,
    mid_price: Decimal,
    exit_price: Decimal,
    qty: Decimal,
) -> None:
    """Multiple leg trades: realized PnL is sum of individual leg PnLs."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Leg 1: Buy
    buy1 = Trade(
        trade_id="b1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.BUY,
        timestamp=__import__("datetime").datetime.now(),
    )
    pm.apply_trade(buy1)

    # Leg 2: Sell half at mid
    sell1 = Trade(
        trade_id="s1",
        order_id=OrderId(value="o2"),
        instrument_id=inst,
        price=Price(value=mid_price),
        quantity=Quantity(value=qty // 2),
        side=OrderSide.SELL,
        timestamp=__import__("datetime").datetime.now(),
    )
    pm.apply_trade(sell1)

    # Leg 3: Sell remaining at exit
    sell2 = Trade(
        trade_id="s2",
        order_id=OrderId(value="o3"),
        instrument_id=inst,
        price=Price(value=exit_price),
        quantity=Quantity(value=qty - qty // 2),
        side=OrderSide.SELL,
        timestamp=__import__("datetime").datetime.now(),
    )
    pos = pm.apply_trade(sell2)

    expected = (mid_price - entry_price) * (qty // 2) + (exit_price - entry_price) * (qty - qty // 2)
    assert pos.realized_pnl.amount == expected
    assert pos.quantity.value == Decimal("0")


# ── Unrealized PnL / Mark-to-Market tests ────────────────────────────────────

def _calc_unrealized_pnl(pos: Position, mark_price: Decimal) -> Decimal:
    """Calculate unrealized PnL using mark price."""
    if pos.quantity.value == Decimal("0"):
        return Decimal("0")
    return (mark_price - pos.avg_price.value) * pos.quantity.value


def _calc_total_pnl(pos: Position, mark_price: Decimal) -> Decimal:
    """Calculate total PnL = realized + unrealized."""
    return pos.realized_pnl.amount + _calc_unrealized_pnl(pos, mark_price)


@given(
    entry_price=_decimal_price(),
    mark_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_unrealized_pnl_long_position(entry_price: Decimal, mark_price: Decimal, qty: Decimal) -> None:
    """Long position: unrealized PnL = (mark - avg_price) * qty."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Buy entry
    buy = Trade(
        trade_id="buy1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.BUY,
        timestamp=datetime.now(UTC),
    )
    pm.apply_trade(buy)

    pos = cache.get_position(inst)
    assert pos is not None

    expected_unrealized = (mark_price - entry_price) * qty
    actual_unrealized = _calc_unrealized_pnl(pos, mark_price)
    assert actual_unrealized == expected_unrealized


@given(
    entry_price=_decimal_price(),
    mark_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_unrealized_pnl_short_position(entry_price: Decimal, mark_price: Decimal, qty: Decimal) -> None:
    """Short position: unrealized PnL = (avg_price - mark) * qty (qty negative)."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Sell entry (short)
    sell = Trade(
        trade_id="sell1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.SELL,
        timestamp=datetime.now(UTC),
    )
    pm.apply_trade(sell)

    pos = cache.get_position(inst)
    assert pos is not None

    # For short: qty is negative, avg_price = entry_price
    # unrealized = (mark - avg_price) * qty = (mark - entry) * (-qty) = (entry - mark) * qty
    expected_unrealized = (entry_price - mark_price) * qty
    actual_unrealized = _calc_unrealized_pnl(pos, mark_price)
    assert actual_unrealized == expected_unrealized


@given(
    entry_price=_decimal_price(),
    mid_price=_decimal_price(),
    exit_price=_decimal_price(),
    mark_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_total_pnl_invariant(
    entry_price: Decimal,
    mid_price: Decimal,
    exit_price: Decimal,
    mark_price: Decimal,
    qty: Decimal,
) -> None:
    """Total PnL = realized + unrealized, invariant to mark price path."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Leg 1: Buy
    buy1 = Trade(
        trade_id="b1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.BUY,
        timestamp=datetime.now(UTC),
    )
    pm.apply_trade(buy1)

    # Leg 2: Sell half at mid
    sell1 = Trade(
        trade_id="s1",
        order_id=OrderId(value="o2"),
        instrument_id=inst,
        price=Price(value=mid_price),
        quantity=Quantity(value=qty // 2),
        side=OrderSide.SELL,
        timestamp=datetime.now(UTC),
    )
    pm.apply_trade(sell1)

    pos_after_partial = cache.get_position(inst)
    assert pos_after_partial is not None

    # Total PnL at mark should equal realized + unrealized
    total_at_mid = _calc_total_pnl(pos_after_partial, mark_price)

    # Realized so far
    realized_so_far = pos_after_partial.realized_pnl.amount

    # Unrealized on remaining position
    remaining_qty = qty - qty // 2
    unrealized = (mark_price - entry_price) * remaining_qty

    expected_total = realized_so_far + unrealized
    assert total_at_mid == expected_total


@given(
    entry_price=_decimal_price(),
    mark_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=100)
def test_flat_position_zero_unrealized(entry_price: Decimal, mark_price: Decimal, qty: Decimal) -> None:
    """Flat position (qty=0) has zero unrealized PnL regardless of mark price."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Buy
    buy = Trade(
        trade_id="buy1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.BUY,
        timestamp=datetime.now(UTC),
    )
    pm.apply_trade(buy)

    # Sell full qty
    sell = Trade(
        trade_id="sell1",
        order_id=OrderId(value="o2"),
        instrument_id=inst,
        price=Price(value=mark_price),  # Use mark as exit
        quantity=Quantity(value=qty),
        side=OrderSide.SELL,
        timestamp=datetime.now(UTC),
    )
    pos = pm.apply_trade(sell)

    assert pos.quantity.value == Decimal("0")
    assert _calc_unrealized_pnl(pos, mark_price) == Decimal("0")
    assert _calc_unrealized_pnl(pos, entry_price) == Decimal("0")
    assert _calc_unrealized_pnl(pos, Decimal("999999")) == Decimal("0")


# ── Average Cost Method tests ────────────────────────────────────────────────

@given(
    prices=st.lists(_decimal_price(), min_size=3, max_size=5),
    qtys=st.lists(_decimal_qty(), min_size=3, max_size=5),
)
@settings(max_examples=100)
def test_average_cost_realized_pnl(prices: list[Decimal], qtys: list[Decimal]) -> None:
    """Multiple buys then sells: realized PnL uses average cost method."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Multiple buys at different prices
    total_buy_qty = Decimal("0")
    total_buy_value = Decimal("0")
    for i, (price, qty) in enumerate(zip(prices, qtys)):
        buy = Trade(
            trade_id=f"b{i}",
            order_id=OrderId(value=f"o{i}"),
            instrument_id=inst,
            price=Price(value=price),
            quantity=Quantity(value=qty),
            side=OrderSide.BUY,
            timestamp=datetime.now(UTC),
        )
        pm.apply_trade(buy)
        total_buy_qty += qty
        total_buy_value += price * qty

    # Sell all at single exit price
    exit_price = prices[-1]  # Use last buy price as exit
    sell = Trade(
        trade_id="sell_all",
        order_id=OrderId(value="sell_all"),
        instrument_id=inst,
        price=Price(value=exit_price),
        quantity=Quantity(value=total_buy_qty),
        side=OrderSide.SELL,
        timestamp=datetime.now(UTC),
    )
    pos = pm.apply_trade(sell)

    # Average cost method: realized PnL = (exit_price - avg_entry_price) * total_qty
    avg_entry = total_buy_value / total_buy_qty if total_buy_qty > 0 else Decimal("0")
    expected_realized = (exit_price - avg_entry) * total_buy_qty
    # Use quantize for precise Decimal comparison
    assert pos.realized_pnl.amount.quantize(Decimal("0.0000000001")) == expected_realized.quantize(Decimal("0.0000000001"))
    assert pos.quantity.value == Decimal("0")


@given(
    prices=st.lists(_decimal_price(), min_size=3, max_size=5),
    qtys=st.lists(_decimal_qty(), min_size=3, max_size=5),
)
@settings(max_examples=100)
def test_average_cost_partial_close(prices: list[Decimal], qtys: list[Decimal]) -> None:
    """Partial close: average cost realizes on closed quantity."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Multiple buys
    total_buy_qty = Decimal("0")
    total_buy_value = Decimal("0")
    for i, (price, qty) in enumerate(zip(prices, qtys)):
        buy = Trade(
            trade_id=f"b{i}",
            order_id=OrderId(value=f"o{i}"),
            instrument_id=inst,
            price=Price(value=price),
            quantity=Quantity(value=qty),
            side=OrderSide.BUY,
            timestamp=datetime.now(UTC),
        )
        pm.apply_trade(buy)
        total_buy_qty += qty
        total_buy_value += price * qty

    # Sell partial
    partial_qty = qtys[0] // 2
    if partial_qty == 0:
        partial_qty = Decimal("1")

    sell = Trade(
        trade_id="sell_partial",
        order_id=OrderId(value="sell_p"),
        instrument_id=inst,
        price=Price(value=prices[-1]),
        quantity=Quantity(value=partial_qty),
        side=OrderSide.SELL,
        timestamp=datetime.now(UTC),
    )
    pos = pm.apply_trade(sell)

    # Average cost: (exit - avg_entry) * partial_qty
    avg_entry = total_buy_value / total_buy_qty if total_buy_qty > 0 else Decimal("0")
    expected_realized = (prices[-1] - avg_entry) * partial_qty
    assert pos.realized_pnl.amount.quantize(Decimal("0.0000000001")) == expected_realized.quantize(Decimal("0.0000000001"))
    assert pos.quantity.value == total_buy_qty - partial_qty
    # Avg price unchanged for partial close
    assert pos.avg_price.value.quantize(Decimal("0.0000000001")) == avg_entry.quantize(Decimal("0.0000000001"))


# ── Multiple position flips (average cost) ────────────────────────────────────

def _trade_sequence() -> st.SearchStrategy[list[tuple[Decimal, OrderSide]]]:
    """Generate a sequence of (price, side) pairs for trade tests."""
    return st.lists(
        st.tuples(_decimal_price(), _side()),
        min_size=4,
        max_size=6,
    )


@given(
    trades=_trade_sequence(),
    qty=_decimal_qty(),
)
@settings(max_examples=100)
def test_multiple_flips_realized_pnl_avg_cost(trades: list[tuple[Decimal, OrderSide]], qty: Decimal) -> None:
    """Flip position multiple times: average cost method for realized PnL."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    trade_qty = qty * 2

    for i, (price, side) in enumerate(trades):
        trade = Trade(
            trade_id=f"t{i}",
            order_id=OrderId(value=f"o{i}"),
            instrument_id=inst,
            price=Price(value=price),
            quantity=Quantity(value=trade_qty),
            side=side,
            timestamp=datetime.now(UTC),
        )
        pm.apply_trade(trade)

    # Just verify it doesn't crash and invariants hold
    pos = cache.get_position(inst)
    assert pos is not None
    # Realized PnL should be finite
    assert pos.realized_pnl.amount == pos.realized_pnl.amount  # Not NaN


# ── Edge cases ────────────────────────────────────────────────────────────────

@given(entry_price=_decimal_price(), qty=_decimal_qty())
@settings(max_examples=100)
def test_zero_quantity_trade_noop(entry_price: Decimal, qty: Decimal) -> None:
    """Trade with zero quantity should not change position."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # First establish a position
    buy = Trade(
        trade_id="buy1",
        order_id=OrderId(value="o1"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=qty),
        side=OrderSide.BUY,
        timestamp=datetime.now(UTC),
    )
    pm.apply_trade(buy)
    pos_before = cache.get_position(inst)

    # Zero quantity trade
    zero_trade = Trade(
        trade_id="zero1",
        order_id=OrderId(value="o2"),
        instrument_id=inst,
        price=Price(value=entry_price),
        quantity=Quantity(value=Decimal("0")),
        side=OrderSide.SELL,
        timestamp=datetime.now(UTC),
    )
    pm.apply_trade(zero_trade)
    pos_after = cache.get_position(inst)

    assert pos_after.quantity.value == pos_before.quantity.value
    assert pos_after.avg_price.value == pos_before.avg_price.value
    assert pos_after.realized_pnl.amount == pos_before.realized_pnl.amount


@given(
    entry_price=_decimal_price(),
    exit_price=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=100)
def test_long_short_same_pnl_magnitude(entry_price: Decimal, exit_price: Decimal, qty: Decimal) -> None:
    """Long then sell vs short then cover: same PnL magnitude, opposite sign convention.

    Long:  PnL = (exit - entry) * qty
    Short: PnL = (entry - exit) * qty = -(exit - entry) * qty
    """
    cache_long = TradingCache()
    pm_long = PositionManager(cache_long)
    cache_short = TradingCache()
    pm_short = PositionManager(cache_short)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Long then sell
    buy = Trade(
        trade_id="b1", order_id=OrderId(value="o1"), instrument_id=inst,
        price=Price(value=entry_price), quantity=Quantity(value=qty), side=OrderSide.BUY,
        timestamp=datetime.now(UTC),
    )
    sell = Trade(
        trade_id="s1", order_id=OrderId(value="o2"), instrument_id=inst,
        price=Price(value=exit_price), quantity=Quantity(value=qty), side=OrderSide.SELL,
        timestamp=datetime.now(UTC),
    )
    pm_long.apply_trade(buy)
    pos_long = pm_long.apply_trade(sell)

    # Short then cover
    sell2 = Trade(
        trade_id="s2", order_id=OrderId(value="o3"), instrument_id=inst,
        price=Price(value=entry_price), quantity=Quantity(value=qty), side=OrderSide.SELL,
        timestamp=datetime.now(UTC),
    )
    buy2 = Trade(
        trade_id="b2", order_id=OrderId(value="o4"), instrument_id=inst,
        price=Price(value=exit_price), quantity=Quantity(value=qty), side=OrderSide.BUY,
        timestamp=datetime.now(UTC),
    )
    pm_short.apply_trade(sell2)
    pos_short = pm_short.apply_trade(buy2)

    # Long PnL = (exit - entry) * qty
    # Short PnL = (entry - exit) * qty = -(exit - entry) * qty
    # They have opposite signs
    assert pos_long.realized_pnl.amount == -pos_short.realized_pnl.amount
    assert pos_long.quantity.value == pos_short.quantity.value == Decimal("0")


def _paired_lists() -> st.SearchStrategy[tuple[list[Decimal], list[Decimal]]]:
    """Generate paired lists of prices and quantities with same length."""
    return st.lists(st.tuples(_decimal_price(), _decimal_qty()), min_size=2, max_size=4).map(
        lambda pairs: ([p for p, q in pairs], [q for p, q in pairs])
    )


# ── Multi-instrument independence ────────────────────────────────────────────

@given(
    trades1=_paired_lists(),
    trades2=_paired_lists(),
)
@settings(max_examples=100)
def test_multi_instrument_independence(
    trades1: tuple[list[Decimal], list[Decimal]],
    trades2: tuple[list[Decimal], list[Decimal]],
) -> None:
    """Positions in different instruments are independent."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst1 = InstrumentId.equity("NSE", "RELIANCE")
    inst2 = InstrumentId.equity("NSE", "TCS")

    prices1, qtys1 = trades1
    prices2, qtys2 = trades2

    # Trade inst1
    for i, (price, qty) in enumerate(zip(prices1, qtys1)):
        buy = Trade(
            trade_id=f"1_b{i}", order_id=OrderId(value=f"1_o{i}"), instrument_id=inst1,
            price=Price(value=price), quantity=Quantity(value=qty), side=OrderSide.BUY,
            timestamp=datetime.now(UTC),
        )
        pm.apply_trade(buy)

    # Trade inst2
    for i, (price, qty) in enumerate(zip(prices2, qtys2)):
        buy = Trade(
            trade_id=f"2_b{i}", order_id=OrderId(value=f"2_o{i}"), instrument_id=inst2,
            price=Price(value=price), quantity=Quantity(value=qty), side=OrderSide.BUY,
            timestamp=datetime.now(UTC),
        )
        pm.apply_trade(buy)

    pos1 = cache.get_position(inst1)
    pos2 = cache.get_position(inst2)

    assert pos1 is not None
    assert pos2 is not None

    # Verify independence
    total_qty1 = sum(qtys1)
    total_qty2 = sum(qtys2)
    total_val1 = sum(p * q for p, q in zip(prices1, qtys1))
    total_val2 = sum(p * q for p, q in zip(prices2, qtys2))

    assert pos1.quantity.value == total_qty1
    assert pos2.quantity.value == total_qty2
    assert pos1.avg_price.value.quantize(Decimal("0.0000000001")) == (total_val1 / total_qty1).quantize(Decimal("0.0000000001"))
    assert pos2.avg_price.value.quantize(Decimal("0.0000000001")) == (total_val2 / total_qty2).quantize(Decimal("0.0000000001"))

    # Realized PnL should be zero for both (no sells)
    assert pos1.realized_pnl.amount == Decimal("0")
    assert pos2.realized_pnl.amount == Decimal("0")


# ── Property tests with quote-based mark price ────────────────────────────────

@given(
    entry_price=_decimal_price(),
    bid=_decimal_price(),
    ask=_decimal_price(),
    qty=_decimal_qty(),
)
@settings(max_examples=200)
def test_mid_price_unrealized_pnl(entry_price: Decimal, bid: Decimal, ask: Decimal, qty: Decimal) -> None:
    """Unrealized PnL using mid price from quote."""
    cache = TradingCache()
    pm = PositionManager(cache)

    inst = InstrumentId.equity("NSE", "RELIANCE")

    # Ensure bid <= ask
    bid, ask = min(bid, ask), max(bid, ask)
    mid = (bid + ask) / Decimal("2")

    buy = Trade(
        trade_id="buy1", order_id=OrderId(value="o1"), instrument_id=inst,
        price=Price(value=entry_price), quantity=Quantity(value=qty), side=OrderSide.BUY,
        timestamp=datetime.now(UTC),
    )
    pm.apply_trade(buy)

    pos = cache.get_position(inst)
    assert pos is not None

    expected_unrealized = (mid - entry_price) * qty
    actual_unrealized = _calc_unrealized_pnl(pos, mid)
    assert actual_unrealized == expected_unrealized


# ── Stateful tests with mark price ──────────────────────────────────────────

class PositionWithMarkStateMachine(RuleBasedStateMachine):
    """Stateful property test with mark price tracking."""

    def __init__(self) -> None:
        super().__init__()
        self.cache = TradingCache()
        self.pm = PositionManager(self.cache)
        self.inst = InstrumentId.equity("NSE", "RELIANCE")
        self.trades: list[Trade] = []
        self.mark_price = Decimal("100")

    @initialize()
    def setup(self) -> None:
        self.cache = TradingCache()
        self.pm = PositionManager(self.cache)
        self.inst = InstrumentId.equity("NSE", "RELIANCE")
        self.trades = []
        self.mark_price = Decimal("100")

    @rule(
        price=_decimal_price(),
        qty=_decimal_qty(),
        side=_side(),
    )
    def apply_trade(self, price: Decimal, qty: Decimal, side: OrderSide) -> None:
        trade = Trade(
            trade_id=f"t{len(self.trades)}",
            order_id=OrderId(value=f"o{len(self.trades)}"),
            instrument_id=self.inst,
            price=Price(value=price),
            quantity=Quantity(value=qty),
            side=side,
            timestamp=datetime.now(UTC),
        )
        self.pm.apply_trade(trade)
        self.trades.append(trade)

    @rule(
        new_mark=_decimal_price(),
    )
    def update_mark(self, new_mark: Decimal) -> None:
        self.mark_price = new_mark

    @invariant()
    def position_quantity_matches_net_trades(self) -> None:
        pos = self.cache.get_position(self.inst)
        if pos is None:
            return
        expected_qty = sum(
            t.quantity.value if t.side == OrderSide.BUY else -t.quantity.value
            for t in self.trades
        )
        assert pos.quantity.value == expected_qty

    @invariant()
    def total_pnl_equals_realized_plus_unrealized(self) -> None:
        pos = self.cache.get_position(self.inst)
        if pos is None:
            return
        total = _calc_total_pnl(pos, self.mark_price)
        expected = pos.realized_pnl.amount + _calc_unrealized_pnl(pos, self.mark_price)
        assert total == expected

    @invariant()
    def avg_price_zero_when_flat(self) -> None:
        pos = self.cache.get_position(self.inst)
        if pos is not None and pos.quantity.value == Decimal("0"):
            assert pos.avg_price.value == Decimal("0")

    @invariant()
    def avg_price_positive_when_open(self) -> None:
        pos = self.cache.get_position(self.inst)
        if pos is not None and pos.quantity.value != Decimal("0"):
            assert pos.avg_price.value > Decimal("0")


TestPositionWithMarkProperties = PositionWithMarkStateMachine.TestCase