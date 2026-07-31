"""Base portfolio adapter for transport + wire adapter pattern brokers."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from domain.entities import Account, Position
from shared.errors import MappingError

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport
    from plugins.brokers.common.wire import BaseWireAdapter

logger = logging.getLogger(__name__)


class BasePortfolioAdapter(ABC):
    """Base portfolio adapter for brokers using transport + wire adapter pattern.

    UpstoxPortfolioAdapter and DhanPortfolioAdapter share the pattern:
    - _transport.get(endpoint) -> raw data
    - _wire.to_position(row) / _wire.to_account(data) -> domain types
    - _to_positions(rows) helper with MappingError logging

    PaperPortfolioAdapter uses a different pattern (direct connection state)
    and should implement the portfolio interface directly without this base.
    """

    def __init__(
        self,
        transport: BaseTransport,
        wire: BaseWireAdapter,
    ) -> None:
        self._transport = transport
        self._wire = wire

    @abstractmethod
    def _positions_endpoint(self) -> str:
        """Endpoint for intraday/day positions."""

    @abstractmethod
    def _holdings_endpoint(self) -> str:
        """Endpoint for long-term holdings."""

    @abstractmethod
    def _funds_endpoint(self) -> str:
        """Endpoint for funds/margin."""

    def _to_positions(self, rows: list[dict[str, Any]]) -> list[Position]:
        """Map raw rows to Position entities, logging unmapped rows."""
        positions: list[Position] = []
        for row in rows:
            try:
                positions.append(self._wire.to_position(row))
            except MappingError as exc:
                logger.warning("portfolio_position_row_unmapped: %s", exc)
        return positions

    def _fetch_rows(self, endpoint: str) -> list[dict[str, Any]]:
        """Fetch and normalize response to list of row dicts."""
        data = self._transport.get(endpoint)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("data", [])
        return []

    def get_positions(self) -> list[Position]:
        """Get intraday/day positions."""
        rows = self._fetch_rows(self._positions_endpoint())
        return self._to_positions(rows)

    def get_holdings(self) -> list[Position]:
        """Get long-term holdings."""
        rows = self._fetch_rows(self._holdings_endpoint())
        return self._to_positions(rows)

    def get_funds(self) -> Account:
        """Get account funds/margin."""
        data = self._transport.get(self._funds_endpoint())
        if isinstance(data, dict):
            return self._wire.to_account(data)
        return self._wire.to_account({})