"""PortfolioModel protocol — portfolio operations abstraction.

Defines the contract for portfolio queries (positions, holdings, funds) that
application services depend on, without coupling to a specific broker gateway.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.entities import Account, Position
from domain.ports.types import BrokerSnapshot
from domain.value_objects import InstrumentId


@runtime_checkable
class PortfolioModel(Protocol):
    """Protocol for portfolio queries."""

    def get_positions(self) -> list[Position]:
        """Current intraday positions (all venues)."""
        ...

    def get_holdings(self) -> list[Position]:
        """Overnight holdings (delivery positions)."""
        ...

    def get_funds(self) -> Account:
        """Account balance / margins."""
        ...

    def get_balance(self) -> Account:
        """Alias for get_funds()."""
        ...

    def mass_status(self) -> BrokerSnapshot:
        """Aggregated snapshot: orders + positions + account."""
        ...


# Backward-compatible alias
PortfolioModelPort = PortfolioModel

__all__ = ["PortfolioModel", "PortfolioModelPort"]