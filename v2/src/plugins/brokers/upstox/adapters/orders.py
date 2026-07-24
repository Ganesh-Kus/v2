"""Upstox orders adapter."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from domain.commands import PlaceOrderCommand
from domain.entities import Order
from domain.enums import OrderStatus
from domain.value_objects import OrderId
from plugins.brokers.common.base_orders import BaseOrdersAdapter
from plugins.brokers.upstox.wire import UpstoxWire
from shared.errors import MappingError

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport

logger = logging.getLogger(__name__)


class UpstoxOrdersAdapter(BaseOrdersAdapter):
    def __init__(self, transport: BaseTransport, wire: UpstoxWire) -> None:
        super().__init__(transport)
        self._wire = wire

    # ── Broker-specific implementations ─────────────────────────────────────

    @property
    def _place_endpoint(self) -> str:
        return "/order/place"

    def _build_place_body(self, command: PlaceOrderCommand) -> dict:
        return self._wire.from_place_command(command)

    def _parse_place_ack(self, ack: dict) -> OrderId:
        return self._wire.to_order_id(ack)

    _cancel_method = "delete"

    def _cancel_endpoint(self, order_id: OrderId) -> str:
        return "/order/cancel"

    def _cancel_params(self, order_id: OrderId) -> dict:
        return {"order_id": order_id.value}

    def _modify_endpoint(self, order_id: OrderId) -> str:
        return "/order/modify"

    def _build_modify_body(self, order_id: OrderId, command: PlaceOrderCommand) -> dict:
        body = self._wire.from_place_command(command)
        body["order_id"] = order_id.value
        return body

    def _fetch_order_endpoint(self, order_id: OrderId) -> str:
        return "/order/history"

    def _parse_fetch_order(self, native: dict) -> Order:
        rows = native.get("data", native) if isinstance(native, dict) else native
        if isinstance(rows, list) and rows:
            return self._wire.to_order(rows[-1])
        return self._wire.to_order({"order_id": "unknown", "status": "open"})

    @property
    def _orderbook_endpoint(self) -> str:
        return "/order/retrieve-all"

    def _parse_orderbook_row(self, row: dict) -> Order:
        return self._wire.to_order(row)

    # ── Gap-fill: SDK methods missing from v2 ──────────────────

    def get_order_list(
        self,
        *,
        status: str = "ALL",
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[Any]:
        """Fetch order list via ``GET /order/retrieve-all``."""
        params = self._wire.to_order_list_params(status=status)
        if from_date:
            params["from_date"] = from_date
        if to_date:
            params["to_date"] = to_date
        native = self._transport.get("/order/retrieve-all", params=params)
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []

    def get_trade_history(
        self,
        instrument_id: Any,
        *,
        from_date: str,
        to_date: str,
    ) -> list[Any]:
        """Fetch trade history via ``GET /order/history``."""
        params = self._wire.to_trade_history_params(
            instrument_id, from_date=from_date, to_date=to_date
        )
        native = self._transport.get("/order/history", params=params)
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []

    # ── eDIS ──────────────────────────────────────────

    def generate_tpin(self, instrument_id: Any, txn_type: str = "BUY") -> dict[str, Any]:
        """Generate TPIN via ``POST /tpin/generate``."""
        payload: dict[str, Any] = {
            "transactionType": txn_type.upper(),
            "instrumentToken": self._wire.instrument_key(instrument_id),
        }
        return self._transport.post("/tpin/generate", json=payload)

    def open_browser_for_tpin(
        self, instrument_id: Any, txn_type: str = "BUY"
    ) -> dict[str, Any]:
        """Open browser-based TPIN flow via ``POST /tpin/generate`` with mode=BROWSER."""
        payload: dict[str, Any] = {
            "transactionType": txn_type.upper(),
            "instrumentToken": self._wire.instrument_key(instrument_id),
            "mode": "BROWSER",
        }
        return self._transport.post("/tpin/generate", json=payload)

    def edis_inquiry(self, instrument_id: Any, txn_type: str = "BUY") -> dict[str, Any]:
        """EDIS inquiry via ``POST /edis/inquiry``."""
        payload: dict[str, Any] = {
            "transactionType": txn_type.upper(),
            "instrumentToken": self._wire.instrument_key(instrument_id),
        }
        return self._transport.post("/edis/inquiry", json=payload)