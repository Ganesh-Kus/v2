"""Domain ports for market data quotes."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.entities import Quote
from domain.value_objects import InstrumentId


@runtime_checkable
class QuoteStore(Protocol):
    """Port for quote persistence."""

    def get(self, instrument_id: InstrumentId) -> Quote | None: ...

    def upsert(self, quote: Quote) -> None: ...