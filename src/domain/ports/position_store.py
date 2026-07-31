"""Domain port for position persistence."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.entities import Position
from domain.value_objects import InstrumentId


@runtime_checkable
class PositionStore(Protocol):
    """Port for position persistence."""

    def get(self, instrument_id: InstrumentId) -> Position | None: ...

    def upsert(self, position: Position) -> None: ...

    def all(self) -> list[Position]: ...