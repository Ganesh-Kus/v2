"""Domain ports for Order Management System."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.entities import Order
from domain.value_objects import CorrelationId, InstrumentId, OrderId


@runtime_checkable
class OrderStore(Protocol):
    """Port for order persistence."""

    def upsert(self, order: Order) -> None: ...

    def get(self, order_id: OrderId) -> Order | None: ...

    def get_by_correlation(self, correlation_id: CorrelationId) -> Order | None: ...

    def all_orders(self) -> list[Order]: ...