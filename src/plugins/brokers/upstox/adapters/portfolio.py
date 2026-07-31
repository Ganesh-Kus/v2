"""Upstox portfolio adapter."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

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
        if config is None:
            from plugins.brokers.upstox.config import UpstoxConfig as _Config

            config = _Config()
        self._config = config

    def _positions_endpoint(self) -> str:
        return "/portfolio/short-term-positions"

    def _holdings_endpoint(self) -> str:
        return "/portfolio/long-term-holdings"

    def _v3(self, path: str) -> str:
        return f"{self._config.base_v3}{path}"

    def _funds_endpoint(self) -> str:
        # Real funds endpoint is v3-on-the-v2-host (api.upstox.com/v3), not
        # api-hft — an absolute URL lets the single v2 HttpTransport serve it.
        return self._v3("/user/get-funds-and-margin")

    def get_profile(self) -> dict:
        """Lightweight auth probe on v2."""
        data = self._transport.get("/user/profile")
        return data if isinstance(data, dict) else {}

    # ── Extended methods not in the core BrokerAdapter protocol ──

    def get_fund_limits(self) -> dict[str, Any]:
        """Fetch fund limits via ``GET /v3/user/get-funds-and-margin``."""
        native = self._transport.get(self._funds_endpoint())
        return native if isinstance(native, dict) else {}

    def get_margin_requirement(self, body: dict[str, Any]) -> dict[str, Any]:
        """Pre-trade margin calculation via ``POST /margin/requirement``."""
        params = self._wire.to_margin_calculator_params(
            instrument_id=body["instrument_id"],
            transaction_type=body["transaction_type"],
            quantity=int(body["quantity"]),
            price=body.get("price"),
            product_type=body.get("product_type", "I"),
        )
        native = self._transport.post("/margin/requirement", json=params)
        return native if isinstance(native, dict) else {}

    def get_trade_book(self) -> list[dict[str, Any]]:
        """Fetch today's executed trades via ``GET /order/trades/get-trades-for-day``."""
        native = self._transport.get("/order/trades/get-trades-for-day")
        if isinstance(native, list):
            return native
        if isinstance(native, dict):
            data = native.get("data", [])
            return data if isinstance(data, list) else []
        return []

    def get_ledger(
        self,
        from_date: str,
        to_date: str,
    ) -> list[dict[str, Any]]:
        """Upstox has no ledger endpoint — honest empty list (matches legacy)."""
        return []

    def convert_position(
        self,
        instrument_id: Any,
        *,
        from_product: str,
        to_product: str,
        quantity: int,
    ) -> dict[str, Any]:
        """Convert position via ``PUT /portfolio/convert-position``."""
        payload = self._wire.to_convert_position_params(
            instrument_id=instrument_id,
            from_product=from_product,
            to_product=to_product,
            quantity=quantity,
        )
        native = self._transport.put("/portfolio/convert-position", json=payload)
        return native if isinstance(native, dict) else {}