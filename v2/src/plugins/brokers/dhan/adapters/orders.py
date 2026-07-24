"""Dhan order placement / cancel / modify / book."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from domain.commands import PlaceOrderCommand
from domain.entities import Order
from domain.value_objects import OrderId
from plugins.brokers.common.base_orders import BaseOrdersAdapter
from plugins.brokers.dhan.wire import DhanWire

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport

logger = logging.getLogger(__name__)


class DhanOrdersAdapter(BaseOrdersAdapter):
    def __init__(self, transport: BaseTransport, wire: DhanWire) -> None:
        super().__init__(transport)
        self._wire = wire

    # ── Broker-specific implementations ─────────────────────────────────────

    @property
    def _place_endpoint(self) -> str:
        return "/orders"

    def _build_place_body(self, command: PlaceOrderCommand) -> dict:
        return self._wire.from_place_command(command)

    def _parse_place_ack(self, ack: dict) -> OrderId:
        return self._wire.to_order_id(ack)

    def _cancel_endpoint(self, order_id: OrderId) -> str:
        return f"/orders/{order_id.value}/cancel"

    def _modify_endpoint(self, order_id: OrderId) -> str:
        return f"/orders/{order_id.value}"

    def _build_modify_body(self, order_id: OrderId, command: PlaceOrderCommand) -> dict:
        return self._wire.from_place_command(command)

    def _fetch_order_endpoint(self, order_id: OrderId) -> str:
        return f"/orders/{order_id.value}"

    def _parse_fetch_order(self, native: dict) -> Order:
        return self._wire.to_order(native)

    @property
    def _orderbook_endpoint(self) -> str:
        return "/orders"

    def _parse_orderbook_row(self, row: dict) -> Order:
        return self._wire.to_order(row)

    # ── Slice / Super / Forever / Kill-switch ───────────────────────────────

    def place_slice_order(self, command: PlaceOrderCommand) -> Any:
        """Place a server-side sliced order via ``POST /orders/slicing``."""
        body = self._wire.from_place_command(command)
        return self._transport.post("/orders/slicing", json=body)

    def place_super_order(self, body: dict[str, Any]) -> Any:
        """Place a super (bracket) order via ``POST /super/orders``."""
        payload = self._wire.to_super_order(body)
        return self._transport.post("/super/orders", json=payload)

    def get_super_order_list(self) -> list[Any]:
        native = self._transport.get("/super/orders")
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []

    def cancel_super_order(self, order_id: str, leg_name: str = "ENTRY") -> Any:
        return self._transport.delete(f"/super/orders/{order_id}/{leg_name}")

    def place_forever(self, body: dict[str, Any]) -> Any:
        payload = self._wire.to_forever(body)
        return self._transport.post("/forever/orders", json=payload)

    def modify_forever(self, order_id: str, body: dict[str, Any]) -> Any:
        payload = self._wire.to_forever(body)
        # Modify payload omits dhanClientId per Dhan API (PUT body).
        payload.pop("dhanClientId", None)
        return self._transport.put(f"/forever/orders/{order_id}", json=payload)

    def cancel_forever(self, order_id: str) -> Any:
        return self._transport.delete(f"/forever/orders/{order_id}")

    def get_forever(self) -> list[Any]:
        native = self._transport.get("/forever/orders")
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []

    def kill_switch(self, enable: bool = True) -> dict[str, Any]:
        action = "ACTIVATE" if enable else "DEACTIVATE"
        return self._transport.post(f"/killswitch?killSwitchStatus={action}", json={})

    def status_kill_switch(self) -> dict[str, Any]:
        native = self._transport.get("/killswitch")
        return native if isinstance(native, dict) else {"data": native}

    # ── Gap-fill: SDK methods missing from v2 ──────────────────

    def modify_super_order(self, order_id: str, command: PlaceOrderCommand) -> Any:
        """Modify a super-order leg via ``PUT /super/orders/{order_id}``."""
        payload = self._wire.to_modify_super_order(order_id, command)
        return self._transport.put(f"/super/orders/{order_id}", json=payload)

    def get_order_list(
        self,
        *,
        status: str = "ALL",
        from_date: str | None = None,
        to_date: str | None = None,
        sector: str | None = None,
    ) -> list[Any]:
        """Fetch order list via ``GET /orders``."""
        params: dict[str, Any] = {"status": status}
        if from_date:
            params["fromDate"] = from_date
        if to_date:
            params["toDate"] = to_date
        if sector:
            params["sector"] = sector
        native = self._transport.get("/orders", params=params)
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []

    def get_trade_history(
        self,
        instrument_id: Any,
        *,
        from_date: str,
        to_date: str,
    ) -> list[Any]:
        """Fetch trade history via ``GET /trades``."""
        params = self._wire.to_trade_history_params(
            instrument_id, from_date=from_date, to_date=to_date
        )
        native = self._transport.get("/trades", params=params)
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []

    # ── eDIS ──────────────────────────────────────────

    def generate_tpin(self, instrument_id: Any, txn_type: str = "BUY") -> dict[str, Any]:
        """Generate TPIN via ``POST /tpin/generate``."""
        payload: dict[str, Any] = {
            "transactionType": txn_type.upper(),
            "instrumentId": getattr(instrument_id, "value", str(instrument_id)),
        }
        return self._transport.post("/tpin/generate", json=payload)

    def open_browser_for_tpin(self, instrument_id: Any, txn_type: str = "BUY") -> dict[str, Any]:
        """Open browser-based TPIN flow via ``POST /tpin/generate`` with mode=BROWSER."""
        payload: dict[str, Any] = {
            "transactionType": txn_type.upper(),
            "instrumentId": getattr(instrument_id, "value", str(instrument_id)),
            "mode": "BROWSER",
        }
        return self._transport.post("/tpin/generate", json=payload)

    def edis_inquiry(self, instrument_id: Any, txn_type: str = "BUY") -> dict[str, Any]:
        """EDIS inquiry via ``POST /edis/inquiry``."""
        payload: dict[str, Any] = {
            "transactionType": txn_type.upper(),
            "instrumentId": getattr(instrument_id, "value", str(instrument_id)),
        }
        return self._transport.post("/edis/inquiry", json=payload)
