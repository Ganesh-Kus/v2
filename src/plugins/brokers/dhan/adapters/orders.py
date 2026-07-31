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

    #: Dhan cancels via DELETE /orders/{id}, not a POST .../cancel postfix.
    _cancel_method = "delete"

    def _cancel_endpoint(self, order_id: OrderId) -> str:
        return f"/orders/{order_id.value}"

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

    # ── Extended methods not in the core BrokerAdapter protocol ──

    def modify_super_order(self, order_id: str, body: dict[str, Any]) -> Any:
        """Modify a super-order leg via ``PUT /super/orders/{order_id}``."""
        payload = self._wire.to_modify_super_order(order_id, body)
        return self._transport.put(f"/super/orders/{order_id}", json=payload)

    def get_order_by_correlation_id(self, correlation_id: str) -> Order:
        """Fetch a single order by its correlation ID via ``GET /orders/external/{id}``."""
        native = self._transport.get(f"/orders/external/{correlation_id}")
        order = self._parse_fetch_order(native)
        if str(order.correlation_id.value) == correlation_id:
            self._cache[order.order_id.value] = order
            self._idempotency.commit(correlation_id, order.order_id.value)
        return order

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

    def generate_tpin(self) -> dict[str, Any]:
        """Generate TPIN for eDIS authorization via ``POST /edis/tpin``."""
        return self._transport.post("/edis/tpin", json={})

    def authorize_edis(self, isin: str, quantity: int, exchange: str) -> dict[str, Any]:
        """Authorize eDIS for selling holdings via ``POST /edis/authorize``."""
        payload = {"isin": isin, "quantity": quantity, "exchange": exchange}
        return self._transport.post("/edis/authorize", json=payload)

    def edis_status(self, isin: str) -> dict[str, Any]:
        """Check eDIS authorization status via ``GET /edis/status/{isin}``."""
        native = self._transport.get(f"/edis/status/{isin}")
        return native.get("data", native) if isinstance(native, dict) else native

    # ── Risk / account (P2): exit_all, pnl_exit, conditional triggers, alerts ──

    def exit_all(self) -> dict[str, Any]:
        """Close all positions and cancel all orders via ``POST /exitall``."""
        native = self._transport.post("/exitall", json={})
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, dict) else {}

    def configure_pnl_exit(
        self,
        *,
        profit_value: Any = None,
        loss_value: Any = None,
        product_types: list[str] | None = None,
        enable_kill_switch: bool = False,
    ) -> dict[str, Any]:
        """Configure auto-exit on cumulative P&L thresholds via ``POST /pnlExit``.

        Rules stay active for the current trading day only (Dhan semantics).
        """
        if profit_value is None and loss_value is None:
            raise ValueError("At least one of profit_value or loss_value is required")
        payload: dict[str, Any] = {"enableKillSwitch": bool(enable_kill_switch)}
        if profit_value is not None:
            payload["profitValue"] = str(profit_value)
        if loss_value is not None:
            payload["lossValue"] = str(loss_value)
        if product_types:
            payload["productType"] = [str(p).upper() for p in product_types]
        native = self._transport.post("/pnlExit", json=payload)
        return native.get("data", native) if isinstance(native, dict) else native

    def stop_pnl_exit(self) -> dict[str, Any]:
        """Disable the active P&L based exit via ``DELETE /pnlExit``."""
        native = self._transport.delete("/pnlExit")
        return native.get("data", native) if isinstance(native, dict) else native

    def get_pnl_exit(self) -> dict[str, Any]:
        """Fetch the currently active P&L exit configuration via ``GET /pnlExit``."""
        native = self._transport.get("/pnlExit")
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, dict) else {}

    def place_conditional_trigger(self, body: dict[str, Any]) -> dict[str, Any]:
        """Place a price-based conditional trigger order via ``POST /alerts/orders``."""
        native = self._transport.post("/alerts/orders", json=body)
        return native.get("data", native) if isinstance(native, dict) else native

    def modify_conditional_trigger(self, alert_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Modify a conditional trigger via ``PUT /alerts/orders/{alert_id}``."""
        native = self._transport.put(f"/alerts/orders/{alert_id}", json=body)
        return native.get("data", native) if isinstance(native, dict) else native

    def delete_conditional_trigger(self, alert_id: str) -> bool:
        """Delete a conditional trigger via ``DELETE /alerts/orders/{alert_id}``."""
        native = self._transport.delete(f"/alerts/orders/{alert_id}")
        return isinstance(native, dict) and native.get("status") == "success"

    def get_conditional_trigger(self, alert_id: str) -> dict[str, Any]:
        """Fetch one conditional trigger via ``GET /alerts/orders/{alert_id}``."""
        native = self._transport.get(f"/alerts/orders/{alert_id}")
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, dict) else {}

    def get_all_conditional_triggers(self) -> list[Any]:
        """List all conditional triggers via ``GET /alerts/orders``."""
        native = self._transport.get("/alerts/orders")
        data = native.get("data", []) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []

    def place_alert(self, body: dict[str, Any]) -> dict[str, Any]:
        """Create a price alert via ``POST /alerts``."""
        native = self._transport.post("/alerts", json=body)
        return native.get("data", native) if isinstance(native, dict) else native

    def get_alert(self, alert_id: str) -> dict[str, Any]:
        """Fetch a price alert via ``GET /alerts/{alert_id}``."""
        native = self._transport.get(f"/alerts/{alert_id}")
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, dict) else {}

    def list_alerts(self) -> list[Any]:
        """Backward-compatible alias for ``get_all_conditional_triggers()``."""
        return self.get_all_conditional_triggers()

    def delete_alert(self, alert_id: str) -> bool:
        """Delete a price alert via ``DELETE /alerts/{alert_id}``."""
        native = self._transport.delete(f"/alerts/{alert_id}")
        return isinstance(native, dict)

    # ── IP management (v2.4+) ─────────────────────────────────────────────

    def set_ip(self, ip_address: str, ip_type: str) -> dict[str, Any]:
        """Whitelist a static IP via ``POST /ip``."""
        payload = {"ipAddress": ip_address, "ipType": ip_type}
        native = self._transport.post("/ip", json=payload)
        return native.get("data", native) if isinstance(native, dict) else native

    def modify_ip(self, ip_address: str, ip_type: str) -> dict[str, Any]:
        """Modify an existing IP configuration via ``PUT /ip``."""
        payload = {"ipAddress": ip_address, "ipType": ip_type}
        native = self._transport.put("/ip", json=payload)
        return native.get("data", native) if isinstance(native, dict) else native

    def get_ip(self) -> list[Any]:
        """Fetch all configured IP addresses via ``GET /ip/getIP``."""
        native = self._transport.get("/ip/getIP")
        data = native.get("data", []) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []
