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

    # ── Gap-fill: SDK methods missing from v2 ──────────────────

    def get_fund_limits(self) -> dict[str, Any]:
        """Fetch fund limits via ``GET /user/get-funds-and-margin``."""
        native = self._transport.get("/user/get-funds-and-margin")
        return native if isinstance(native, dict) else {}

    def get_margin_requirement(self, body: dict[str, Any]) -> dict[str, Any]:
        """Pre-trade margin calculation via ``POST /margin-calculator``."""
        params = self._wire.to_margin_calculator_params(
            instrument_id=body["instrument_id"],
            transaction_type=body["transaction_type"],
            quantity=int(body["quantity"]),
            price=body.get("price"),
            product_type=body.get("product_type", "I"),
        )
        native = self._transport.post("/margin-calculator", json=params)
        return native if isinstance(native, dict) else {}

    def get_trade_book(self) -> list[dict[str, Any]]:
        """Fetch trade book via ``GET /order/retrieve-all``."""
        native = self._transport.get("/order/retrieve-all")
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
        """Fetch ledger via ``GET /ledger``."""
        params = self._wire.to_ledger_params(from_date=from_date, to_date=to_date)
        native = self._transport.get("/ledger", params=params)
        if isinstance(native, list):
            return native
        if isinstance(native, dict):
            data = native.get("data", [])
            return data if isinstance(data, list) else []
        return []

    def convert_position(
        self,
        instrument_id: Any,
        *,
        from_product: str,
        to_product: str,
        quantity: int,
    ) -> dict[str, Any]:
        """Convert position via ``POST /portfolio/convert``."""
        payload = self._wire.to_convert_position_params(
            instrument_id=instrument_id,
            from_product=from_product,
            to_product=to_product,
            quantity=quantity,
        )
        native = self._transport.post("/portfolio/convert", json=payload)
        return native if isinstance(native, dict) else {}