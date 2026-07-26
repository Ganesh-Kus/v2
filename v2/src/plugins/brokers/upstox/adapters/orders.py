"""Upstox orders adapter.

Order mutators (place/modify/cancel/details) and GTT hit the HFT host
(``api-hft.upstox.com``); order book/list/day-trades/kill-switch stay on the
v2 host (``api.upstox.com/v2``). A single ``HttpTransport`` built on the v2
base_url serves both: the HFT-routed endpoint methods below return absolute
URLs, and ``HttpTransport._request`` passes any path starting with ``http``
straight through instead of joining it to its own base_url — same bearer
token, same rate limiter, just a different host on the wire.
"""

from __future__ import annotations

import dataclasses
import logging
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from domain.commands import PlaceOrderCommand
from domain.entities import Order
from domain.value_objects import CorrelationId, OrderId, Quantity
from plugins.brokers.common.base_orders import BaseOrdersAdapter
from plugins.brokers.upstox.wire import UpstoxWire

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport
    from plugins.brokers.upstox.config import UpstoxConfig

logger = logging.getLogger(__name__)


class UpstoxOrdersAdapter(BaseOrdersAdapter):
    def __init__(
        self,
        transport: BaseTransport,
        wire: UpstoxWire,
        *,
        config: UpstoxConfig | None = None,
    ) -> None:
        super().__init__(transport)
        self._wire = wire
        if config is None:
            from plugins.brokers.upstox.config import UpstoxConfig as _Config

            config = _Config()
        self._config = config

    def _hft(self, path: str) -> str:
        return f"{self._config.base_hft}{path}"

    # ── Broker-specific implementations (HFT host) ──────────────────────────

    @property
    def _place_endpoint(self) -> str:
        return self._hft("/order/place")

    def _build_place_body(self, command: PlaceOrderCommand) -> dict:
        return self._wire.from_place_command(command)

    def _parse_place_ack(self, ack: dict) -> OrderId:
        return self._wire.to_order_id(ack)

    _cancel_method = "delete"

    def _cancel_endpoint(self, order_id: OrderId) -> str:
        return self._hft("/order/cancel")

    def _cancel_params(self, order_id: OrderId) -> dict:
        return {"order_id": order_id.value}

    def _modify_endpoint(self, order_id: OrderId) -> str:
        return self._hft("/order/modify")

    def _build_modify_body(self, order_id: OrderId, command: PlaceOrderCommand) -> dict:
        body = self._wire.from_place_command(command)
        body["order_id"] = order_id.value
        return body

    def _fetch_order_endpoint(self, order_id: OrderId) -> str:
        return self._hft("/order/details")

    def _parse_fetch_order(self, native: dict) -> Order:
        data = native.get("data", native) if isinstance(native, dict) else native
        if isinstance(data, list):
            if not data:
                raise ValueError("Upstox order details returned no rows")
            return self._wire.to_order(data[-1])
        return self._wire.to_order(data)

    def get_order(self, order_id: OrderId) -> Order:
        """Override base: HFT ``/order/details`` needs ``order_id`` as a query param."""
        native = self._transport.get(
            self._fetch_order_endpoint(order_id), params={"order_id": order_id.value}
        )
        order = self._parse_fetch_order(native)
        self._cache[order_id.value] = order
        return order

    # ── Order book / list / day-trades (v2 host) ────────────────────────────

    @property
    def _orderbook_endpoint(self) -> str:
        return "/order/retrieve-all"

    def _parse_orderbook_row(self, row: dict) -> Order:
        return self._wire.to_order(row)

    def get_order_list(
        self,
        *,
        status: str = "ALL",
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[Any]:
        """Fetch order list via ``GET /order/retrieve-all`` (v2 host).

        Upstox's order book has no server-side status/date filter — only
        ``status`` is applied here, client-side, for API-shape parity.
        """
        native = self._transport.get("/order/retrieve-all")
        data = native.get("data", native) if isinstance(native, dict) else native
        rows = data if isinstance(data, list) else []
        if status and status.upper() != "ALL":
            rows = [r for r in rows if str(r.get("status", "")).upper() == status.upper()]
        return rows

    def get_order_by_correlation_id(self, correlation_id: str) -> Any:
        """Match by ``tag`` in the order book — Upstox has no lookup-by-tag endpoint."""
        for row in self.get_order_list():
            if isinstance(row, dict) and row.get("tag") == correlation_id:
                return row
        return None

    def get_trade_history(
        self,
        instrument_id: Any,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[Any]:
        """Fetch today's executed trades via ``GET /order/trades/get-trades-for-day``.

        Upstox has no date-range trade-history endpoint, only "today's
        trades" — ``from_date``/``to_date`` are accepted for signature
        parity with Dhan but are not sent to the broker.
        """
        native = self._transport.get("/order/trades/get-trades-for-day")
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, list) else []

    # ── Slice: client-side multi-place (Upstox has no server-side slice) ───

    def place_slice_order(
        self, command: PlaceOrderCommand, *, slice_quantity: int | None = None
    ) -> list[OrderId]:
        """Slice a large order into multiple child market/limit orders.

        Upstox has no server-side slice endpoint (unlike Dhan's
        ``/orders/slicing``) — this mirrors legacy's ``UpstoxSliceAdapter``:
        repeated idempotent ``place_order`` calls, each with its own
        correlation id so none collide in the idempotency cache.
        """
        total = int(command.quantity.value)
        qty_per_slice = slice_quantity if slice_quantity and slice_quantity > 0 else total
        order_ids: list[OrderId] = []
        remaining = total
        while remaining > 0:
            qty = min(qty_per_slice, remaining)
            child = dataclasses.replace(
                command,
                quantity=Quantity(value=Decimal(qty)),
                correlation_id=CorrelationId(value=uuid4()),
            )
            order_ids.append(self.place_order(child))
            remaining -= qty
        return order_ids

    # ── GTT ("forever" surface) — HFT place/modify/cancel; no list endpoint ─

    def place_forever(self, body: dict[str, Any]) -> Any:
        """Place a GTT order via ``POST /order/gtt/place`` (HFT host)."""
        payload = self._wire.to_gtt_place(body)
        return self._transport.post(self._hft("/order/gtt/place"), json=payload)

    def modify_forever(self, order_id: str, body: dict[str, Any]) -> Any:
        """Modify a GTT order via ``PUT /order/gtt/modify/{order_id}`` (HFT host)."""
        payload = self._wire.to_gtt_modify(order_id, body)
        return self._transport.put(self._hft(f"/order/gtt/modify/{order_id}"), json=payload)

    def cancel_forever(self, order_id: str) -> Any:
        """Cancel a GTT order via ``DELETE /order/gtt/cancel/{order_id}`` (HFT host)."""
        return self._transport.delete(self._hft(f"/order/gtt/cancel/{order_id}"))

    def get_forever(self) -> list[Any]:
        """Upstox has no list-all GTT endpoint — honest empty list (matches legacy)."""
        return []

    # ── Kill switch (v2 host: GET/PUT /user/kill-switch) ────────────────────

    def kill_switch(self, enable: bool = True) -> dict[str, Any]:
        status = "ENABLED" if enable else "DISABLED"
        payload = {"kill_switch_status": [{"status": status}]}
        native = self._transport.put("/user/kill-switch", json=payload)
        return native if isinstance(native, dict) else {"data": native}

    def status_kill_switch(self) -> dict[str, Any]:
        native = self._transport.get("/user/kill-switch")
        return native if isinstance(native, dict) else {"data": native}

    # ── Risk / account (P2) ──────────────────────────────────────────────────

    def exit_all(self) -> dict[str, Any]:
        """Close all positions and cancel all orders via ALL-segment kill-switch
        deactivation. Upstox has no dedicated ``/exitall`` endpoint (unlike
        Dhan) — segment-wide kill-switch deactivation is the closest
        equivalent (mirrors legacy ``UpstoxExitAllAdapter``).
        """
        payload = {"kill_switch_status": [{"segment": "ALL", "status": "DEACTIVATE"}]}
        native = self._transport.put("/user/kill-switch", json=payload)
        return {
            "success": True,
            "positions_closed": 0,
            "orders_cancelled": 0,
            "message": "All segments deactivated via kill switch",
            "raw": native if isinstance(native, dict) else {},
        }

    def place_cover_order(self, command: PlaceOrderCommand, *, stop_loss_price: Any) -> OrderId:
        """Cover order emulation — Upstox has no native bracket/cover product.

        Attaches ``stop_loss_price`` as the entry's trigger price and places
        a normal order through the existing idempotent ``place_order`` path
        (client-side emulation only — no fake REST path, mirrors legacy
        ``UpstoxCoverOrderAdapter``).
        """
        if command.trigger_price is None:
            command = dataclasses.replace(command, trigger_price=stop_loss_price)
        return self.place_order(command)

    def exit_cover_order(self, order_id: OrderId) -> None:
        """Exit a cover order — plain cancel (mirrors legacy)."""
        self.cancel_order(order_id)

    # ── Static IP management ─────────────────────────────────────────────

    def get_static_ip(self) -> dict[str, Any]:
        """Fetch the whitelisted static IP via ``GET /user/ip``."""
        native = self._transport.get("/user/ip")
        return native if isinstance(native, dict) else {"data": native}

    def set_static_ip(self, primary: str, secondary: str | None = None) -> dict[str, Any]:
        """Set the whitelisted static IP via ``PUT /user/ip``."""
        payload: dict[str, Any] = {"ip": primary}
        if secondary:
            payload["secondary_ip"] = secondary
        native = self._transport.put("/user/ip", json=payload)
        return native if isinstance(native, dict) else {"data": native}
