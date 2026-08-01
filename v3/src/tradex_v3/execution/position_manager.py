"""PositionManager — projects fills into Position qty/avg/realized_pnl (F13, D-18).

Weighted average on open / same-side increase; realized PnL on reduce/flip
(fill price vs avg). Operates from a ``Fill`` or a filled ``Order``.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from tradex_v3.domain.enums import OrderSide
from tradex_v3.domain.execution import Fill, Order, Position
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.value_objects import InstrumentId, Money, Price, Quantity
from tradex_v3.execution.trading_cache import TradingCache

_CURRENCY = "INR"


class PositionManager:
    def __init__(self, cache: TradingCache) -> None:
        self._cache = cache

    def apply(self, order: Order) -> Position:
        if order.price is None:
            raise ValueError("cannot apply a fill without a price")
        fill = Fill(
            order_id=order.order_id,
            instrument=order.instrument,
            side=order.side,
            quantity=order.filled_quantity,
            price=order.price,
        )
        return self.apply_fill(fill)

    def apply_fill(self, fill: Fill) -> Position:
        existing = self._cache.get_position(fill.instrument)
        if existing is None:
            pos = Position(
                instrument=fill.instrument,
                quantity=Quantity(value=Decimal(0)),
                avg_price=Price(value=Decimal(0)),
                realized_pnl=Money(amount=Decimal(0), currency=_CURRENCY),
                unrealized_pnl=Money(amount=Decimal(0), currency=_CURRENCY),
            )
        else:
            pos = existing

        signed = fill.quantity.value if fill.side is OrderSide.BUY else -fill.quantity.value
        old_qty = pos.quantity.value
        new_qty = old_qty + signed

        if old_qty == 0 or (old_qty > 0 and signed > 0) or (old_qty < 0 and signed < 0):
            # opening / increasing same side — weighted average
            if new_qty == 0:
                avg = Decimal(0)
            else:
                avg = (
                    pos.avg_price.value * abs(old_qty) + fill.price.value * abs(signed)
                ) / abs(new_qty)
            realized = pos.realized_pnl
        else:
            # reducing / flipping — realize PnL on the closed qty
            closed = min(abs(old_qty), abs(signed))
            if old_qty > 0:
                pnl = (fill.price.value - pos.avg_price.value) * closed
            else:
                pnl = (pos.avg_price.value - fill.price.value) * closed
            realized = Money(
                amount=pos.realized_pnl.amount + pnl,
                currency=pos.realized_pnl.currency,
            )
            if new_qty == 0:
                avg = Decimal(0)
            elif (old_qty > 0) != (new_qty > 0):
                # flipped — leftover opens at the trade price
                avg = fill.price.value
            else:
                avg = pos.avg_price.value

        pos = replace(
            pos,
            quantity=Quantity(value=new_qty),
            avg_price=Price(value=avg),
            realized_pnl=realized,
        )
        self._cache.set_position(pos)
        return pos

    def get_position(self, instrument: Instrument | InstrumentId | str) -> Position | None:
        return self._cache.get_position(instrument)


__all__ = ["PositionManager"]
