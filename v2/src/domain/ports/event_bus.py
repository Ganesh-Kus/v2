"""EventBus protocol — fire-and-forget message publishing.

The ExecutionEngine and other application components publish domain events
(OrderPlaced, OrderFilled, RiskBreached, etc.) via this port. Infrastructure
provides the concrete implementation (in-memory, persistent log, Kafka, etc.).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class EventBus(Protocol):
    """Protocol for publishing domain events."""

    def publish(self, message: object) -> None:
        """Publish a message to all subscribers. Never blocks."""
        ...


# Backward-compatible aliases for existing codebase references.
MessageBusPort = EventBus
EventBusPort = EventBus

__all__ = ["EventBus", "MessageBusPort", "EventBusPort"]