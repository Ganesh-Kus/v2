"""Domain port for PositionManager."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.entities import Order, Position
from domain.value_objects import InstrumentId


@runtime_checkable
class PositionManager(Protocol):
    """Port for position management."""

    def apply(self, order: Order) -> Position: ...

    def apply_trade(self, trade: "Trade") -> Position: ...

    def get(self, instrument_id: InstrumentId) -> Position | None: ...


# Forward reference for Trade
from domain.entities import Trade