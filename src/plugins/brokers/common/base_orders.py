"""Base Orders Adapter — shared idempotency + cache logic for all brokers."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import structlog

from domain.commands import PlaceOrderCommand
from domain.entities import Order
from domain.enums import OrderStatus
from domain.value_objects import OrderId
from plugins.brokers.common.idempotency import IdempotencyCache
from shared.errors import OrderStateUncertain, OrderSubmissionUncertain

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport

# structlog, not stdlib logging: picks up correlation_id automatically via the
# shared processor chain in shared.logging.setup (structlog.contextvars).
logger = structlog.get_logger(__name__)


class BaseOrdersAdapter(ABC):
    """Base class for broker order adapters with shared idempotency + cache.

    Subclasses implement broker-specific HTTP endpoints and wire mapping.
    """

    def __init__(self, transport: BaseTransport) -> None:
        self._transport = transport
        self._cache: dict[str, Order] = {}
        self._idempotency = IdempotencyCache()

    # ── Idempotent place_order (shared) ──────────────────────────────────────

    def place_order(self, command: PlaceOrderCommand) -> OrderId:
        cid = str(command.correlation_id.value)
        cached = self._idempotency.get(cid)
        if cached is not None:
            return OrderId(value=cached)
        if not self._idempotency.reserve(cid):
            if self._idempotency.is_unresolved(cid):
                raise OrderSubmissionUncertain(
                    f"order correlation {cid} requires broker reconciliation before retry"
                )
            # Another caller is placing with the same cid — wait for it.
            for _ in range(50):
                cached = self._idempotency.get(cid)
                if cached is not None:
                    return OrderId(value=cached)
                if self._idempotency.is_unresolved(cid):
                    raise OrderSubmissionUncertain(
                        f"order correlation {cid} requires broker reconciliation before retry"
                    )
                time.sleep(0.1)
            raise OrderSubmissionUncertain(
                f"order correlation {cid} did not complete; broker reconciliation is required"
            )
        post_attempted = False
        try:
            body = self._build_place_body(command)
            post_attempted = True
            ack = self._transport.post(self._place_endpoint, json=body)
            oid = self._parse_place_ack(ack)
        except Exception as exc:
            # Once the transport call is entered, the venue may have accepted
            # the order even when no response or parseable ACK returned.
            if post_attempted:
                self._idempotency.mark_unresolved(cid)
                if isinstance(exc, OrderSubmissionUncertain):
                    raise
                raise OrderSubmissionUncertain(
                    f"order correlation {cid} may have been accepted; "
                    "broker reconciliation is required"
                ) from exc
            self._idempotency.clear_reservation(cid)
            raise
        self._idempotency.commit(cid, oid.value)
        order = Order(
            order_id=oid,
            instrument_id=command.instrument_id,
            side=command.side,
            order_type=command.order_type,
            quantity=command.quantity,
            price=command.price,
            time_in_force=command.time_in_force,
            status=OrderStatus.PENDING,
            correlation_id=command.correlation_id,
        )
        order = order.transition_to(OrderStatus.SUBMITTED)
        self._cache[oid.value] = order
        return oid

    # ── Abstract methods (broker-specific) ──────────────────────────────────

    @property
    @abstractmethod
    def _place_endpoint(self) -> str:
        """HTTP endpoint for place order (e.g., '/orders' or '/order/place')."""

    @abstractmethod
    def _build_place_body(self, command: PlaceOrderCommand) -> dict:
        """Build broker-specific place order request body."""

    @abstractmethod
    def _parse_place_ack(self, ack: dict) -> OrderId:
        """Extract OrderId from broker place order response."""

    # ── Cancel / Modify (shared pattern, broker-specific endpoints) ──────────

    #: HTTP method for cancel_order — brokers vary (Dhan: POST, Upstox: DELETE).
    _cancel_method: str = "post"

    def cancel_order(self, order_id: OrderId) -> None:
        endpoint = self._cancel_endpoint(order_id)
        params = self._cancel_params(order_id)
        if self._cancel_method == "delete":
            self._transport.delete(endpoint, params=params)
        else:
            self._transport.post(endpoint, json=params or {})
        cached = self._cache.get(order_id.value)
        if cached is not None and cached.status not in (
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
        ):
            self._cache[order_id.value] = cached.transition_to(OrderStatus.CANCELLED)

    @abstractmethod
    def _cancel_endpoint(self, order_id: OrderId) -> str:
        """HTTP endpoint for cancel order (e.g., '/orders/{id}/cancel')."""

    def _cancel_params(self, order_id: OrderId) -> dict | None:
        """Query params / body for cancel_order. Override if broker needs them."""
        return None

    def modify_order(self, order_id: OrderId, command: PlaceOrderCommand) -> None:
        body = self._build_modify_body(order_id, command)
        self._transport.put(self._modify_endpoint(order_id), json=body)

    @abstractmethod
    def _modify_endpoint(self, order_id: OrderId) -> str:
        """HTTP endpoint for modify order (e.g., '/orders/{id}')."""

    @abstractmethod
    def _build_modify_body(self, order_id: OrderId, command: PlaceOrderCommand) -> dict:
        """Build broker-specific modify order request body."""

    # ── Order fetch (shared cache-then-fetch pattern) ───────────────────────

    def get_order(self, order_id: OrderId) -> Order:
        params = self._fetch_order_params(order_id)
        if order_id.value in self._cache:
            try:
                if params is None:
                    native = self._transport.get(self._fetch_order_endpoint(order_id))
                else:
                    native = self._transport.get(self._fetch_order_endpoint(order_id), params=params)
                order = self._parse_fetch_order(native)
                self._cache[order_id.value] = order
                return order
            except Exception as exc:
                raise OrderStateUncertain(
                    f"latest state for order {order_id.value} is unavailable; "
                    "cached state was preserved for diagnostics"
                ) from exc
        if params is None:
            native = self._transport.get(self._fetch_order_endpoint(order_id))
        else:
            native = self._transport.get(self._fetch_order_endpoint(order_id), params=params)
        order = self._parse_fetch_order(native)
        self._cache[order_id.value] = order
        return order

    def _fetch_order_params(self, order_id: OrderId) -> dict[str, str] | None:
        """Optional query parameters for broker-specific order detail calls."""
        return None

    @abstractmethod
    def _fetch_order_endpoint(self, order_id: OrderId) -> str:
        """HTTP endpoint for fetching single order (e.g., '/orders/{id}')."""

    @abstractmethod
    def _parse_fetch_order(self, native: dict) -> Order:
        """Parse broker response into domain Order."""

    # ── Orderbook (shared pattern) ──────────────────────────────────────────

    def get_orderbook(self) -> list[Order]:
        data = self._transport.get(self._orderbook_endpoint)
        rows = data if isinstance(data, list) else data.get("data", [])
        orders: list[Order] = []
        for r in rows:
            try:
                orders.append(self._parse_orderbook_row(r))
            except Exception as exc:  # noqa: BLE001 — skip malformed broker rows
                logger.warning("orderbook_row_unmapped: %s", exc)
        return orders

    @property
    @abstractmethod
    def _orderbook_endpoint(self) -> str:
        """HTTP endpoint for orderbook (e.g., '/orders')."""

    @abstractmethod
    def _parse_orderbook_row(self, row: dict) -> Order:
        """Parse single orderbook row into domain Order."""