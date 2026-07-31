"""FillSource protocol — abstract fill venue for ExecutionEngine.

Defines the contract that all fill sources (Simulated, Paper, Broker, Replay)
must satisfy so ExecutionEngine can depend on the Protocol, not concrete classes.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.commands import PlaceOrderCommand
from domain.entities import Order
from domain.value_objects import OrderId


@runtime_checkable
class FillSource(Protocol):
    """Protocol for order fill sources — backtest, paper, live broker, replay."""

    def submit(self, command: PlaceOrderCommand) -> Order:
        """Submit an order and return the resulting Order (may be FILLED, SUBMITTED, etc.)."""
        ...

    def cancel(self, order_id: OrderId) -> None:
        """Cancel an open order by ID. No-op if not supported by the venue."""
        ...


# Backward-compatible alias for existing imports.
FillSourcePort = FillSource

__all__ = ["FillSource", "FillSourcePort"]