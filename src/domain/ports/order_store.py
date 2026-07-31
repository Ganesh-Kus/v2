"""OrderStore protocol — order persistence abstraction for ExecutionEngine.

Allows the engine to store/retrieve orders without depending on a specific
storage implementation (in-memory, Redis, SQLite, etc.).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.entities import Order
from domain.value_objects import CorrelationId, OrderId


@runtime_checkable
class OrderStore(Protocol):
    """Protocol for order storage."""

    def upsert(self, order: Order) -> None:
        """Insert or update an order."""
        ...

    def get(self, order_id: OrderId) -> Order | None:
        """Retrieve an order by its ID."""
        ...

    def get_by_correlation(self, correlation_id: CorrelationId) -> Order | None:
        """Retrieve an order by its correlation ID."""
        ...

    def all_orders(self) -> list[Order]:
        """Return all stored orders."""
        ...


# Backward-compatible alias
OrderStorePort = OrderStore

__all__ = ["OrderStore", "OrderStorePort"]