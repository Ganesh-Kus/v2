"""Upstox orders adapter."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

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