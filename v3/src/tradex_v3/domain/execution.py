"""Execution and portfolio objects (FDS 05 §6.7/§6.8, D-10/D-11/D-13).

Order lifecycle (FDS §7.3): NEW -> PENDING -> ACK -> PARTIALLY_FILLED -> FILLED
-> CANCELLED -> REJECTED. ``Order.transition_to`` returns a new frozen Order —
status changes via the state machine, never raw field writes (D-10).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from tradex_v3.domain.enums import (
    OrderSide,
    OrderStatus,
    OrderType,
    ProductType,
    TimeInForce,
)
from tradex_v3.domain.errors import OrderRejectedError
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.serialization import Serializable
from tradex_v3.domain.value_objects import AccountId, CorrelationId, Money, OrderId, Price, Quantity

_LEGAL_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.NEW: frozenset({OrderStatus.PENDING, OrderStatus.CANCELLED, OrderStatus.REJECTED}),
    OrderStatus.PENDING: frozenset({OrderStatus.ACK, OrderStatus.CANCELLED, OrderStatus.REJECTED}),
    OrderStatus.ACK: frozenset(
        {
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
        }
    ),
    OrderStatus.PARTIALLY_FILLED: frozenset(
        {OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED}
    ),
    OrderStatus.FILLED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
    OrderStatus.SUBMITTED: frozenset(
        {OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED, OrderStatus.CANCELLED}
    ),
    OrderStatus.UNKNOWN: frozenset(),
}


@dataclass(frozen=True, slots=True)
class OrderRequest(Serializable):
    instrument: Instrument
    side: OrderSide
    order_type: OrderType
    quantity: Quantity
    price: Price | None = None
    trigger_price: Price | None = None
    time_in_force: TimeInForce = TimeInForce.DAY
    product_type: ProductType = ProductType.INTRADAY
    correlation_id: CorrelationId | None = None
    tag: str | None = None
    # Optional broker-extension legs. Ordinary orders leave these unset;
    # Dhan super-orders require target and stop-loss explicitly so the adapter
    # never invents protective prices from a single trigger value.
    target_price: Price | None = None
    stop_loss_price: Price | None = None
    trailing_jump: Price | None = None


@dataclass(frozen=True, slots=True)
class Order(Serializable):
    """Durable order record. Mirrors all ``OrderRequest`` fields so OMS
    snapshots, replay, and backtests never lose order intent (e.g. SL orders
    keep their ``trigger_price``). Status changes only via ``transition_to``.
    """

    order_id: OrderId
    instrument: Instrument
    side: OrderSide
    order_type: OrderType
    quantity: Quantity
    price: Price | None
    time_in_force: TimeInForce
    status: OrderStatus
    correlation_id: CorrelationId | None = None
    trigger_price: Price | None = None
    product_type: ProductType = ProductType.INTRADAY
    tag: str | None = None
    filled_quantity: Quantity = field(default_factory=lambda: Quantity(value=Decimal("0")))
    # Optional broker-extension legs follow the historical positional fields
    # so existing Order(...) callers keep binding filled_quantity correctly.
    target_price: Price | None = None
    stop_loss_price: Price | None = None
    trailing_jump: Price | None = None

    def transition_to(self, new_status: OrderStatus) -> Order:
        allowed = _LEGAL_TRANSITIONS.get(self.status, frozenset())
        if new_status not in allowed:
            raise OrderRejectedError(f"illegal order transition {self.status} -> {new_status}")
        return Order(
            order_id=self.order_id,
            instrument=self.instrument,
            side=self.side,
            order_type=self.order_type,
            quantity=self.quantity,
            price=self.price,
            time_in_force=self.time_in_force,
            status=new_status,
            correlation_id=self.correlation_id,
            trigger_price=self.trigger_price,
            product_type=self.product_type,
            tag=self.tag,
            target_price=self.target_price,
            stop_loss_price=self.stop_loss_price,
            trailing_jump=self.trailing_jump,
            filled_quantity=self.filled_quantity,
        )


@dataclass(frozen=True, slots=True)
class OrderReceipt(Serializable):
    order_id: OrderId
    status: OrderStatus = OrderStatus.SUBMITTED
    message: str = "submitted"


@dataclass(frozen=True, slots=True)
class Fill(Serializable):
    order_id: OrderId
    instrument: Instrument
    side: OrderSide
    quantity: Quantity
    price: Price
    timestamp: datetime = field(default_factory=lambda: datetime.now().astimezone())


@dataclass(frozen=True, slots=True)
class Position(Serializable):
    instrument: Instrument
    quantity: Quantity
    avg_price: Price
    realized_pnl: Money
    unrealized_pnl: Money


@dataclass(frozen=True, slots=True)
class Account(Serializable):
    account_id: AccountId
    balance: Money
    margin: Money
    equity: Money


@dataclass(frozen=True, slots=True)
class AccountSnapshot(Serializable):
    account_id: AccountId
    balance: Money | None = None
    margin: Money | None = None
    equity: Money | None = None


@dataclass(frozen=True, slots=True)
class PortfolioSnapshot(Serializable):
    positions: list[Position] = field(default_factory=list)
    account: Account | None = None


__all__ = [
    "Account",
    "AccountSnapshot",
    "Fill",
    "Order",
    "OrderReceipt",
    "OrderRequest",
    "PortfolioSnapshot",
    "Position",
]
