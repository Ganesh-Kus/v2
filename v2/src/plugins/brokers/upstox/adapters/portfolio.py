"""Upstox portfolio adapter."""

from __future__ import annotations

from typing import TYPE_CHECKING

from domain.entities import Account, Position
from plugins.brokers.common.portfolio_base import BasePortfolioAdapter
from plugins.brokers.upstox.wire import UpstoxWire

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport
    from plugins.brokers.upstox.config import UpstoxConfig


class UpstoxPortfolioAdapter(BasePortfolioAdapter):
    def __init__(
        self,
        transport: BaseTransport,
        wire: UpstoxWire | None = None,
        *,
        config: UpstoxConfig | None = None,
    ) -> None:
        super().__init__(transport, wire or UpstoxWire())
        self._config = config

    def _positions_endpoint(self) -> str:
        return "/portfolio/short-term-positions"

    def _holdings_endpoint(self) -> str:
        return "/portfolio/long-term-holdings"

    def _funds_endpoint(self) -> str:
        return "/user/get-funds-and-margin"

    def get_profile(self) -> dict:
        """Lightweight auth probe on v2."""
        data = self._transport.get("/user/profile")
        return data if isinstance(data, dict) else {}