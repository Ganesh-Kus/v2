"""Base order command adapter with shared idempotency and transport logic.

This module extracts the common order placement flow used by both Upstox and Dhan:
- Idempotency reserve/commit/clear protocol (prevents duplicate broker calls)
- Risk manager integration (pre-trade risk checks)
- Transport error handling (maps broker errors to OrderResponse)
- Event publishing for successful orders

Provider-specific subclasses only need to implement:
- _resolve_instrument_key(request): map symbol/exchange to broker instrument key
- _build_place_payload(request, instrument_key): construct broker-specific payload
- _call_broker_place(payload): execute the actual broker API call
- _map_broker_response(result): convert broker response to OrderResponse
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from brokers.common.idempotency import IdempotencyCache, IdempotencyCachePort
from brokers.common.transport_errors import order_response_from_transport_error
from domain.entities import OrderResponse
from domain.exceptions import OrderError
from domain.models.dtos import BrokerOrderPayload
from domain.ports.event_bus import EventBus
from domain.ports.risk_manager import RiskManagerPort
from infrastructure.event_bus.event_bus import EventBus as InfraEventBus

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=OrderResponse)


class BaseOrderCommandAdapter(ABC, Generic[T]):
    """Base order command adapter with shared idempotency + transport logic.

    Subclasses implement broker-specific:
    - Instrument resolution (_resolve_instrument_key)
    - Payload building (_build_place_payload)
    - Broker API call (_call_broker_place)
    - Response mapping (_map_broker_response)

    The base class handles:
    - Idempotency reserve/commit/clear protocol (thread-safe)
    - Risk manager pre-check
    - Exception handling + transport error mapping
    - Successful response caching + event publishing
    """

    def __init__(
        self,
        idempotency_cache: IdempotencyCachePort[T] | None = None,
        *,
        risk_manager: RiskManagerPort | None = None,
        event_bus: EventBus | InfraEventBus | None = None,
        ttl_seconds: float = 300.0,
        max_cache_size: int = 10_000,
    ) -> None:
        """Initialize the base order command adapter.

        Args:
            idempotency_cache: Optional pre-configured idempotency cache.
                If not provided, a new IdempotencyCache is created.
            risk_manager: Optional risk manager for pre-trade checks.
            event_bus: Optional event bus for publishing ORDER_PLACED events.
            ttl_seconds: TTL for idempotency cache entries (default 300s).
            max_cache_size: Maximum cache entries (default 10_000).
        """
        self._idempotency_cache = idempotency_cache or IdempotencyCache[T](
            ttl=ttl_seconds, max_size=max_cache_size
        )
        self._risk_manager = risk_manager
        self._event_bus = event_bus

    # ── Public API ──────────────────────────────────────────────────────────

    def place_order(self, request: BrokerOrderPayload) -> T:
        """Place an order with idempotency protection.

        Implements the reserve/commit/clear protocol:
        1. Check cache for existing result (fast path)
        2. Reserve correlation_id (blocks concurrent same-ID calls)
        3. Execute placement (risk check -> instrument resolve -> broker call)
        4. On success: commit result to cache, publish event
        5. On failure: clear reservation, return error response

        Args:
            request: Broker order payload with correlation_id for idempotency

        Returns:
            OrderResponse (success or failure with broker error details)
        """
        cid = request.correlation_id
        if cid and self._idempotency_cache is not None:
            # Fast path: return cached result if available
            cached = self._idempotency_cache.get(cid)
            if cached is not None:
                logger.info("idempotency_hit", extra={"correlation_id": cid})
                return cached

            # Reserve: block other callers with same correlation_id
            if not self._idempotency_cache.reserve(cid):
                logger.info("idempotency_waiting", extra={"correlation_id": cid})
                for _ in range(50):  # wait up to 5 seconds
                    cached = self._idempotency_cache.get(cid)
                    if cached is not None:
                        return cached
                    time.sleep(0.1)
                raise OrderError(
                    "concurrent placement for same correlation_id timed out"
                )

        _post_sent = [False]
        try:
            response = self._place_order_impl(request, _post_sent)
        except Exception:
            # Only clear reservation if POST was never sent.
            # If POST succeeded but response parsing failed, the order may
            # have been placed on the broker — clearing would allow a
            # duplicate retry (P0.4 fix).
            if cid and self._idempotency_cache is not None and not _post_sent[0]:
                self._idempotency_cache.clear_reservation(cid)
            raise

        # On broker-level failure (risk reject, validation error), clear
        # reservation so a corrected retry can proceed.
        if cid and self._idempotency_cache is not None and not response.success:
            self._idempotency_cache.clear_reservation(cid)

        return response

    # ── Abstract methods (provider-specific) ────────────────────────────────

    @abstractmethod
    def _resolve_instrument_key(self, request: BrokerOrderPayload) -> str:
        """Resolve broker-specific instrument key from symbol/exchange/segment.

        Args:
            request: Broker order payload with symbol, exchange, exchange_segment

        Returns:
            Broker-specific instrument key/token

        Raises:
            InstrumentNotFoundError: if instrument cannot be resolved
        """
        ...

    @abstractmethod
    def _build_place_payload(
        self,
        request: BrokerOrderPayload,
        instrument_key: str,
    ) -> Any:
        """Build broker-specific place order payload.

        Args:
            request: Broker order payload
            instrument_key: Resolved instrument key from _resolve_instrument_key

        Returns:
            Broker-specific payload dict/object
        """
        ...

    @abstractmethod
    def _call_broker_place(self, payload: Any) -> Any:
        """Execute the broker place order API call.

        Args:
            payload: Broker-specific payload from _build_place_payload

        Returns:
            Raw broker response (dict, protobuf, etc.)

        Raises:
            Exception: on transport error (network, auth, rate limit, etc.)
        """
        ...

    @abstractmethod
    def _map_broker_response(self, result: Any) -> T:
        """Map raw broker response to domain OrderResponse.

        Args:
            result: Raw broker response from _call_broker_place

        Returns:
            Typed OrderResponse (success=True with order_id, or success=False with error)
        """
        ...

    # ── Internal implementation ─────────────────────────────────────────────

    def _place_order_impl(
        self,
        request: BrokerOrderPayload,
        _post_sent: list[bool] | None = None,
    ) -> T:
        """Internal order placement with risk check and broker call.

        Args:
            request: Broker order payload
            _post_sent: Optional mutable flag set to True after broker call
                (used to track whether POST was sent for reservation cleanup)

        Returns:
            OrderResponse from broker
        """
        # Pre-trade risk check
        if self._risk_manager is not None:
            preview_order = self._to_preview_order(request)
            risk_result = self._risk_manager.check_order(preview_order)
            if not risk_result.allowed:
                return self._error_response(f"Risk check failed: {risk_result.reason}")

        # Resolve instrument
        instrument_key = self._resolve_instrument_key(request)

        # Build and send payload
        payload = self._build_place_payload(request, instrument_key)

        try:
            result = self._call_broker_place(payload)
        except Exception as exc:
            return order_response_from_transport_error(exc)

        if _post_sent is not None:
            _post_sent[0] = True

        # Map broker response to domain response
        response = self._map_broker_response(result)

        # On success: cache result and publish event
        if response.success:
            if request.correlation_id and self._idempotency_cache is not None:
                self._idempotency_cache.commit(request.correlation_id, response)
            self._publish_order_placed(request, response)

        return response

    def _to_preview_order(self, request: BrokerOrderPayload) -> Any:
        """Convert request to domain Order for risk check.

        Subclasses may override to provide provider-specific mapping.
        """
        from decimal import Decimal
        from domain.enums import (
            OrderStatus,
            OrderType,
            ProductType,
            Side,
            Validity,
        )
        from domain.ports.time_service import get_current_clock

        return type("PreviewOrder", (), {
            "order_id": "",
            "symbol": request.symbol or "",
            "exchange": request.exchange or "NSE",
            "side": Side(request.transaction_type.value),
            "order_type": OrderType(request.order_type.value),
            "quantity": request.quantity,
            "price": request.price or Decimal("0"),
            "trigger_price": request.trigger_price or Decimal("0"),
            "product_type": ProductType(request.product_type.value),
            "validity": Validity(request.validity.value),
            "status": OrderStatus.OPEN,
            "timestamp": get_current_clock().now(),
            "correlation_id": request.correlation_id,
        })()

    def _publish_order_placed(
        self, request: BrokerOrderPayload, response: OrderResponse
    ) -> None:
        """Publish ORDER_PLACED event if event bus is configured."""
        if self._event_bus is None:
            return

        try:
            from domain.ports.execution_context import is_oms_managed_submit

            if is_oms_managed_submit():
                return  # OMS handles its own events
        except (RuntimeError, OSError):
            return

        try:
            from dataclasses import replace
            from domain.events import DomainEvent

            order = replace(
                self._to_preview_order(request),
                order_id=response.order_id or "",
                status=response.status or self._to_preview_order(request).status,
            )
        except (RuntimeError, OSError):
            return

        self._event_bus.publish(
            DomainEvent.now(
                "ORDER_PLACED",
                {"order": order},
                symbol=order.symbol,
                source=self.__class__.__name__,
            )
        )

    def _error_response(self, message: str) -> T:
        """Create a failed OrderResponse."""
        from domain.entities import OrderResponse
        return OrderResponse.fail(message)  # type: ignore[return-value]

    # ── Cancel/Modify (provider-specific, minimal base) ─────────────────────

    @abstractmethod
    def cancel_order(self, order_id: str) -> T:
        """Cancel an order via broker API."""
        ...

    @abstractmethod
    def modify_order(self, order_id: str, **changes: Any) -> T:
        """Modify an order via broker API."""
        ...