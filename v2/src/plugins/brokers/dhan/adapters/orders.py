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
