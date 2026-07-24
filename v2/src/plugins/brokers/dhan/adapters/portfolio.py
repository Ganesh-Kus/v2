"""Dhan portfolio — positions / holdings / funds / margin / ledger / trades."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from domain.entities import Account
from domain.value_objects import InstrumentId
from plugins.brokers.common.portfolio_base import BasePortfolioAdapter
from plugins.brokers.dhan.wire import DhanWire

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport


class DhanPortfolioAdapter(BasePortfolioAdapter):
    def __init__(self, transport: BaseTransport, wire: DhanWire | None = None) -> None:
        super().__init__(transport, wire or DhanWire())

    def _positions_endpoint(self) -> str:
        return "/positions"

    def _holdings_endpoint(self) -> str:
        return "/holdings"

    def _funds_endpoint(self) -> str:
        return "/fundlimit"

    def get_fund_limits(self) -> dict[str, Any]:
        """Raw fund-limit breakdown (same endpoint as get_funds, unparsed)."""
        native = self._transport.get("/fundlimit")
        return native if isinstance(native, dict) else {"data": native}

    def get_margin_requirement(self, body: dict[str, Any]) -> dict[str, Any]:
        """Pre-trade margin via ``POST /margincalculator``.

        *body* must include ``instrument_id`` (InstrumentId) plus quantity,
        transaction_type, product_type, and optionally price/order_type.
        """
        instrument_id = body["instrument_id"]
        if not isinstance(instrument_id, InstrumentId):
            raise TypeError("get_margin_requirement requires instrument_id: InstrumentId")
        wire: DhanWire = self._wire  # type: ignore[assignment]
        payload = {
            "dhanClientId": wire.client_id,
            "exchangeSegment": wire.get_segment(instrument_id),
            "transactionType": str(body["transaction_type"]).upper(),
            "quantity": int(body["quantity"]),
            "productType": str(body.get("product_type", "INTRADAY")).upper(),
            "securityId": wire.security_id(instrument_id),
            "price": float(body.get("price", 0)),
        }
        if body.get("order_type"):
            payload["orderType"] = str(body["order_type"]).upper()
        native = self._transport.post("/margincalculator", json=payload)
        return native if isinstance(native, dict) else {"data": native}

    def get_ledger(self, from_date: str, to_date: str) -> list[dict[str, Any]]:
        native = self._transport.get(f"/ledger?from-date={from_date}&to-date={to_date}")
        if isinstance(native, list):
            return native
        if isinstance(native, dict):
            data = native.get("data", [])
            return data if isinstance(data, list) else []
        return []

    def get_trade_book(self) -> list[dict[str, Any]]:
        native = self._transport.get("/trades")
        if isinstance(native, list):
            return native
        if isinstance(native, dict):
            data = native.get("data", [])
            return data if isinstance(data, list) else []
        return []

    def convert_position(self, body: dict[str, Any]) -> dict[str, Any]:
        """Convert product type via ``POST /positions/convert``."""
        instrument_id = body["instrument_id"]
        if not isinstance(instrument_id, InstrumentId):
            raise TypeError("convert_position requires instrument_id: InstrumentId")
        wire: DhanWire = self._wire  # type: ignore[assignment]
        payload = {
            "dhanClientId": wire.client_id,
            "fromProductType": str(body["from_product_type"]).upper(),
            "exchangeSegment": wire.get_segment(instrument_id),
            "positionType": str(body.get("position_type", "LONG")).upper(),
            "securityId": wire.security_id(instrument_id),
            "tradingSymbol": instrument_id.underlying,
            "convertQty": int(body["quantity"]),
            "toProductType": str(body["to_product_type"]).upper(),
        }
        native = self._transport.post("/positions/convert", json=payload)
        return native if isinstance(native, dict) else {"data": native}

    def get_profile(self) -> dict[str, Any]:
        native = self._transport.get("/userprofile")
        if isinstance(native, dict):
            data = native.get("data", native)
            return data if isinstance(data, dict) else {"data": data}
        return {}
