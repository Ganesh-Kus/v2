"""DataAdapter protocol — market data access abstraction.

Defines the contract for market data queries (quotes, LTP, depth, history)
that strategies and other components depend on, without coupling to a
specific broker's data feed.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from domain.entities import Bar, Instrument, MarketDepth, Quote
from domain.value_objects import InstrumentId, Price, TimeFrame


@runtime_checkable
class DataAdapter(Protocol):
    """Protocol for market data access."""

    def get_quote(self, instrument_id: InstrumentId) -> Quote:
        """Full quote (bid/ask/size)."""
        ...

    def get_ltp(self, instrument_id: InstrumentId) -> Price:
        """Last traded price."""
        ...

    def get_depth(self, instrument_id: InstrumentId) -> MarketDepth:
        """Market depth (order book)."""
        ...

    def get_history(
        self,
        instrument_id: InstrumentId,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
    ) -> list[Bar]:
        """Historical bars for the given timeframe and range."""
        ...

    def search(self, query: str) -> list[Instrument]:
        """Search instruments by symbol/name."""
        ...

    def load_instruments(self) -> None:
        """Load/refresh instrument master (if applicable)."""
        ...


# Backward-compatible aliases
MarketDataAdapter = DataAdapter
DataAdapterPort = DataAdapter
MarketDataAdapterPort = DataAdapter

__all__ = [
    "DataAdapter",
    "DataAdapterPort",
    "MarketDataAdapter",
    "MarketDataAdapterPort",
]