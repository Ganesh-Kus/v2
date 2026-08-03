"""ExecutionEngine — single order spine (F12, D-18): idempotency → risk → fill → OMS.

The engine never invokes the fill source when risk denies, dedupes by
correlation id, and applies fills to positions only when the order reaches
FILLED. Collaborators are injectable; a ``risk_manager`` of ``None`` means NO
risk gate runs — WS-L must wire the real risk manager before any live use.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from tradex_v3.domain.enums import OrderStatus
from tradex_v3.domain.errors import OrderRejectedError, OrderSubmissionUnknownError
from tradex_v3.domain.execution import Order, OrderReceipt, OrderRequest, Position
from tradex_v3.domain.value_objects import CorrelationId, OrderId
from tradex_v3.execution.reconciliation import DriftItem, ReconciliationEngine

_TERMINAL_STATUSES = frozenset(
    {OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED, OrderStatus.UNKNOWN}
)


# ---------------------------------------------------------------------------
# Risk gate
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RiskCheckResult:
    approved: bool
    reason: str = ""


@runtime_checkable
class RiskManager(Protocol):
    def check_order(
        self, request: OrderRequest, context: object | None = None
    ) -> RiskCheckResult: ...


class DefaultRiskManager:
    """Minimal fail-closed runtime risk gate (N9, D-25).

    The boot path supplies this manager so configured kill-switch and notional
    limits are enforced before a fill source is called. Market orders cannot be
    sized against a notional limit without a known price and are rejected when
    such a limit is configured.
    """

    def __init__(
        self,
        *,
        kill_switch_default: bool = False,
        max_order_notional: Decimal | float | None = None,
        live_orders_enabled: bool = True,
    ) -> None:
        self._kill_switch = kill_switch_default
        self._max_order_notional = (
            Decimal(str(max_order_notional)) if max_order_notional is not None else None
        )
        self._live_orders_enabled = live_orders_enabled
        self._kill_reason = "configured default" if kill_switch_default else ""

    def check_order(self, request: OrderRequest, context: object | None = None) -> RiskCheckResult:
        del context
        if not self._live_orders_enabled:
            return RiskCheckResult(approved=False, reason="live order gate disabled")
        if self._kill_switch:
            return RiskCheckResult(
                approved=False,
                reason=f"kill switch active: {self._kill_reason or 'manual halt'}",
            )
        if self._max_order_notional is not None:
            if request.price is None:
                return RiskCheckResult(
                    approved=False,
                    reason="order notional cannot be evaluated without a price",
                )
            notional = abs(request.price.value * request.quantity.value)
            if notional > self._max_order_notional:
                return RiskCheckResult(
                    approved=False,
                    reason=(f"order notional {notional} exceeds limit {self._max_order_notional}"),
                )
        return RiskCheckResult(approved=True)

    def activate_kill_switch(self, reason: str = "") -> None:
        self._kill_switch = True
        self._kill_reason = reason or "manual halt"


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IdempotencyDuplicate:
    """A completed idempotent request — its recorded result is returned."""

    result: Any


@runtime_checkable
class IdempotencyGuard(Protocol):
    def check_and_reserve(self, correlation_id: CorrelationId) -> IdempotencyDuplicate | None: ...
    def record_result(self, correlation_id: CorrelationId, result: Any) -> None: ...
    def release(self, correlation_id: CorrelationId) -> None: ...


class MemoryIdempotencyGuard:
    """In-process correlation-id dedupe with reservation + release."""

    def __init__(self) -> None:
        self._reserved: set[str] = set()
        self._completed: dict[str, Any] = {}
        self._lock = threading.RLock()

    def check_and_reserve(self, correlation_id: CorrelationId) -> IdempotencyDuplicate | None:
        key = str(correlation_id.value)
        with self._lock:
            if key in self._completed:
                return IdempotencyDuplicate(result=self._completed[key])
            if key in self._reserved:
                raise RuntimeError(f"idempotency key is already reserved: {key}")
            self._reserved.add(key)
            return None

    def record_result(self, correlation_id: CorrelationId, result: Any) -> None:
        key = str(correlation_id.value)
        with self._lock:
            self._completed[key] = result
            self._reserved.discard(key)

    def release(self, correlation_id: CorrelationId) -> None:
        with self._lock:
            self._reserved.discard(str(correlation_id.value))


# ---------------------------------------------------------------------------
# Order store
# ---------------------------------------------------------------------------


@runtime_checkable
class OrderStore(Protocol):
    def upsert(self, order: Order) -> None: ...
    def get(self, order_id: OrderId) -> Order | None: ...
    def all_orders(self) -> list[Order]: ...


class InMemoryOrderStore:
    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}

    def upsert(self, order: Order) -> None:
        self._orders[order.order_id.value] = order

    def get(self, order_id: OrderId) -> Order | None:
        key = order_id.value if isinstance(order_id, OrderId) else str(order_id)
        return self._orders.get(key)

    def all_orders(self) -> list[Order]:
        return list(self._orders.values())


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


class ExecutionEngine:
    """Orchestrates the place path. Never calls the fill source when risk denies."""

    def __init__(
        self,
        *,
        fill_source: Any,
        risk_manager: RiskManager | None = None,
        idempotency_guard: IdempotencyGuard | None = None,
        order_store: OrderStore | None = None,
        position_manager: Any | None = None,
        position_cache: Any | None = None,
        message_bus: Any | None = None,
    ) -> None:
        self._fill = fill_source
        self._risk = risk_manager
        self._idem = idempotency_guard or MemoryIdempotencyGuard()
        self._store = order_store or InMemoryOrderStore()
        self._position_manager = position_manager
        self._position_cache = position_cache
        self._bus = message_bus
        self._reconciler = ReconciliationEngine()

    def submit(self, request: OrderRequest) -> OrderReceipt:
        corr = request.correlation_id
        if corr is not None:
            prior = self._idem.check_and_reserve(corr)
            if isinstance(prior, IdempotencyDuplicate):
                return prior.result
        submitted_to_fill = False
        try:
            if self._risk is not None:
                check = self._risk.check_order(request)
                if not check.approved:
                    raise OrderRejectedError(check.reason or "risk denied")
            order = self._fill.submit(request)
            submitted_to_fill = bool(getattr(self._fill, "submission_boundary_crossed", True))
            self._store.upsert(order)
            if (
                order.status is OrderStatus.FILLED
                and self._position_manager is not None
                and not (
                    bool(getattr(self._fill, "position_projection_owned", False))
                    and getattr(self._fill, "position_projection_cache", None)
                    is self._position_cache
                )
            ):
                self._position_manager.apply(order)
        except Exception as exc:
            submitted_to_fill = submitted_to_fill or bool(
                getattr(self._fill, "submission_boundary_crossed", False)
            )
            if corr is not None:
                if submitted_to_fill:
                    # Once the venue boundary has been crossed, releasing the
                    # key would permit a duplicate real-money submission. Keep
                    # the reservation and surface an explicit unknown outcome;
                    # reconciliation must resolve it by correlation/provider id.
                    raise OrderSubmissionUnknownError(
                        "order submission outcome is unknown; reconcile before retrying"
                    ) from exc
                self._idem.release(corr)
            raise
        receipt = OrderReceipt(order_id=order.order_id, status=order.status)
        if corr is not None:
            self._idem.record_result(corr, receipt)
        return receipt

    def cancel(self, order_id: OrderId) -> None:
        self._fill.cancel(order_id)

    def get_order(self, order_id: OrderId) -> Order | None:
        return self._store.get(order_id)

    def all_orders(self) -> list[Order]:
        return self._store.all_orders()

    def trip_kill_switch(self, reason: str = "") -> None:
        """Halt new submissions and cancel every open order."""
        activate = getattr(self._risk, "activate_kill_switch", None)
        if activate is not None:
            activate(reason)
        for order in self._store.all_orders():
            if order.status not in _TERMINAL_STATUSES:
                self._fill.cancel(order.order_id)

    def reconcile(
        self,
        *,
        broker_orders: list[Order] | None = None,
        broker_positions: list[Position] | None = None,
        local_positions: list[Position] | None = None,
    ) -> list[DriftItem]:
        """Compare local state vs broker snapshots (F25, D-20). Side-effect free."""
        drifts: list[DriftItem] = []
        if broker_orders is not None:
            drifts.extend(self._reconciler.compare_orders(self._store.all_orders(), broker_orders))
        if broker_positions is not None:
            local = local_positions
            if local is None and self._position_cache is not None:
                local = self._position_cache.all_positions()
            drifts.extend(self._reconciler.compare_positions(local or [], broker_positions))
        return drifts


__all__ = [
    "DefaultRiskManager",
    "ExecutionEngine",
    "IdempotencyDuplicate",
    "IdempotencyGuard",
    "InMemoryOrderStore",
    "MemoryIdempotencyGuard",
    "OrderStore",
    "RiskCheckResult",
    "RiskManager",
]
