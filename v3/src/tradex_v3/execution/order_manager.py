"""OrderManager — drives the FDS §7.3 state machine; stores results in the cache (F13, D-18).

v3 chain: PENDING -> ACK -> PARTIALLY_FILLED/FILLED (terminal CANCELLED/REJECTED).
``SUBMITTED`` is a receipt-only alias (D-14) and is never reached from PENDING.
"""

from __future__ import annotations

from dataclasses import replace

from tradex_v3.domain.enums import OrderSide, OrderStatus, OrderType, ProductType, TimeInForce
from tradex_v3.domain.errors import OrderRejectedError
from tradex_v3.domain.execution import Order
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.value_objects import CorrelationId, OrderId, Price, Quantity
from tradex_v3.execution.trading_cache import TradingCache


class OrderManager:
    def __init__(self, cache: TradingCache) -> None:
        self._cache = cache

    def create_pending(
        self,
        *,
        order_id: OrderId,
        instrument: Instrument,
        side: OrderSide,
        order_type: OrderType,
        quantity: Quantity,
        price: Price | None,
        time_in_force: TimeInForce,
        correlation_id: CorrelationId | None = None,
        trigger_price: Price | None = None,
        product_type: ProductType = ProductType.INTRADAY,
        tag: str | None = None,
        target_price: Price | None = None,
        stop_loss_price: Price | None = None,
        trailing_jump: Price | None = None,
    ) -> Order:
        order = Order(
            order_id=order_id,
            instrument=instrument,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            time_in_force=time_in_force,
            status=OrderStatus.PENDING,
            correlation_id=correlation_id,
            trigger_price=trigger_price,
            product_type=product_type,
            tag=tag,
            target_price=target_price,
            stop_loss_price=stop_loss_price,
            trailing_jump=trailing_jump,
        )
        self._cache.set_order(order)
        return order

    def upsert(self, order: Order) -> None:
        self._cache.set_order(order)

    def get_order(self, order_id: OrderId) -> Order:
        order = self._cache.get_order(order_id)
        if order is None:
            raise KeyError(f"order not found: {order_id.value}")
        return order

    def apply_ack(self, order_id: OrderId) -> Order:
        return self._transition(order_id, OrderStatus.ACK)

    def apply_fill(self, order_id: OrderId, filled_qty: Quantity) -> Order:
        order = self.get_order(order_id)
        new_filled = order.filled_quantity.value + filled_qty.value
        if new_filled > order.quantity.value:
            raise OrderRejectedError(
                f"fill qty {new_filled} exceeds order qty {order.quantity.value}"
            )
        target = (
            OrderStatus.FILLED
            if new_filled == order.quantity.value
            else OrderStatus.PARTIALLY_FILLED
        )
        order = order.transition_to(target)
        order = replace(order, filled_quantity=Quantity(value=new_filled))
        self._cache.set_order(order)
        return order

    def apply_cancel(self, order_id: OrderId) -> Order:
        return self._transition(order_id, OrderStatus.CANCELLED)

    def apply_reject(self, order_id: OrderId) -> Order:
        return self._transition(order_id, OrderStatus.REJECTED)

    def apply_unknown(self, order_id: OrderId) -> Order:
        # UNKNOWN is not on any legal transition path (D-14: it records
        # unmappable broker statuses). This is the one documented forced write.
        order = self.get_order(order_id)
        order = replace(order, status=OrderStatus.UNKNOWN)
        self._cache.set_order(order)
        return order

    def _transition(self, order_id: OrderId, status: OrderStatus) -> Order:
        order = self.get_order(order_id)
        order = order.transition_to(status)
        self._cache.set_order(order)
        return order


__all__ = ["OrderManager"]
