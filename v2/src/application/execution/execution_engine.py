"""ExecutionEngine — single order spine: idempotency → risk → fill → OMS."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from application.execution.order_store import InMemoryOrderStore
from application.execution.protocols import (
    FillSource,
    IdempotencyGuard,
    MessageBusPort,
    OrderStore,
    RiskCheckResult,
    RiskManager,
)
from application.oms.position_manager import PositionManager
from domain.ports import AuditSink, PositionStore, QuoteStore
from domain.reconciliation import DriftItem, ReconciliationEngine
from application.risk.context import RiskContext
from domain.commands import PlaceOrderCommand
from domain.entities import Order, Position
from domain.enums import DriftSeverity, OrderStatus, RiskLevel
from domain.events import OrderFilled, OrderPlaced, ReconciliationCompleted, ReconciliationDrift, RiskBreached, Shutdown
from domain.value_objects import (
    ComponentId,
    CorrelationId,
    InstrumentId,
    OrderId,
    Quantity,
)
from infrastructure.observability.metrics import metrics
from shared.logging.setup import correlation_context
from infrastructure.observability.tracing import trace_fill_source_submit, trace_risk_check

_OPEN_STATUSES = frozenset({OrderStatus.PENDING, OrderStatus.SUBMITTED, OrderStatus.PARTIALLY_FILLED})
_SEVERITY_RANK = {DriftSeverity.LOW: 0, DriftSeverity.MEDIUM: 1, DriftSeverity.HIGH: 2}


class ExecutionEngine:
    """Orchestrates place path. NEVER calls fill_source when risk denies."""

    def __init__(
        self,
        *,
        fill_source: FillSource,
        risk_manager: RiskManager,
        idempotency_guard: IdempotencyGuard,
        order_store: OrderStore | None = None,
        position_store: PositionStore | None = None,
        quote_store: QuoteStore | None = None,
        message_bus: MessageBusPort | None = None,
        clock: Any | None = None,
        audit_sink: AuditSink | None = None,
    ) -> None:
        self._fill = fill_source
        self._risk = risk_manager
        self._idem = idempotency_guard
        self._bus = message_bus
        self._clock = clock
        self._audit_sink = audit_sink
        self._reconciler = ReconciliationEngine()
        self._order_count = 0
        if order_store is not None:
            self._store: OrderStore = order_store
        else:
            self._store = InMemoryOrderStore()
        self._position_store = position_store
        self._quote_store = quote_store

    def submit(self, command: PlaceOrderCommand) -> Order | None:
        with correlation_context(str(command.correlation_id.value)):
            start = time.perf_counter()
            self._audit(command)
            prior = self._idem.check_and_reserve(command.correlation_id)
            if prior is not None:
                return prior  # type: ignore[return-value]

            with trace_risk_check():
                check = self._risk.check_order(command, self._risk_context())
            self._audit(check)
            if not getattr(check, "approved", False):
                self._on_risk_deny(command, check)
                self._idem.record_result(command.correlation_id, None)
                metrics.orders_rejected.inc(mode="unknown", reason="risk")
                return None

            fill_start = time.perf_counter()
            with trace_fill_source_submit(mode="unknown"):
                order = self._fill.submit(command)
            metrics.fill_source_latency.observe(time.perf_counter() - fill_start, mode="unknown")

            self._order_count += 1
            self._apply_oms(order)
            self._idem.record_result(command.correlation_id, order)
            self._publish_success(order)

            metrics.orders_submitted.inc(mode="unknown")
            if order.status.name == "FILLED":
                metrics.orders_filled.inc(mode="unknown")
            metrics.order_latency.observe(time.perf_counter() - start, mode="unknown")
            return order

    def on_order_command(self, command: PlaceOrderCommand) -> Order | None:
        return self.submit(command)

    def cancel(self, order_id: OrderId) -> None:
        self._fill.cancel(order_id)

    def trip_kill_switch(self, reason: str = "") -> None:
        """Halt new submissions, cancel every open order, broadcast Shutdown."""
        activate = getattr(self._risk, "activate_kill_switch", None)
        if activate is not None:
            activate(reason)
        for order in self._store.all_orders():
            if order.status in _OPEN_STATUSES:
                self._fill.cancel(order.order_id)
        if self._bus is not None:
            self._bus.publish(
                Shutdown(
                    timestamp=self._now(),
                    source=ComponentId(value="execution-engine"),
                    reason=reason or "kill switch",
                )
            )
        metrics.kill_switch_active.set(1)

    def reconcile(
        self,
        *,
        broker_orders: list[Order] | None = None,
        broker_positions: list[Position] | None = None,
    ) -> list[DriftItem]:
        """Compare local cache vs broker snapshot; publish drift/completed events.

        No auto-trigger on broker reconnect yet — call this from an operator, CLI
        command, or future connection-lifecycle hook once one exists.
        """
        started = time.perf_counter()
        drifts: list[DriftItem] = []
        if broker_orders is not None:
            drifts += self._reconciler.compare_orders(self._store.all_orders(), broker_orders)
        if broker_positions is not None:
            local_positions = list(self._get_positions().values())
            drifts += self._reconciler.compare_positions(local_positions, broker_positions)

        if self._bus is not None:
            if drifts:
                severity = max((d.severity for d in drifts), key=lambda s: _SEVERITY_RANK[s])
                self._bus.publish(
                    ReconciliationDrift(
                        timestamp=self._now(),
                        source=ComponentId(value="execution-engine"),
                        drift_items=[f"{d.kind}:{d.key}:{d.reason}" for d in drifts],
                        severity=severity,
                    )
                )
                for d in drifts:
                    metrics.reconciliation_drifts.inc(kind=d.kind, severity=d.severity.name)
            duration_ms = int((time.perf_counter() - started) * 1000)
            self._bus.publish(
                ReconciliationCompleted(
                    timestamp=self._now(),
                    source=ComponentId(value="execution-engine"),
                    items_healed=0,
                    duration_ms=duration_ms,
                )
            )
        metrics.reconciliation_duration.observe(time.perf_counter() - started)
        return drifts

    def _audit(self, event: Any) -> None:
        if self._audit_sink is not None:
            self._audit_sink.record(event)

    def _risk_context(self) -> RiskContext:
        """Build RiskContext from real PositionStore state (positions, PnL, order count)."""
        positions = self._get_positions()
        daily_pnl = self._compute_daily_pnl(positions)
        available_margin = self._compute_available_margin()
        return RiskContext(
            positions=positions,
            daily_pnl=daily_pnl,
            order_count=self._order_count,
            available_margin=available_margin,
        )

    def _get_positions(self) -> dict[InstrumentId, Position]:
        """Pull live positions from the PositionStore."""
        if self._position_store is None:
            return {}
        snap = self._position_store.snapshot()
        raw = snap.get("positions", {})
        return {pos.instrument_id: pos for pos in raw.values()}

    def _compute_daily_pnl(self, positions: dict[InstrumentId, Position]) -> Decimal:
        """Sum realized PnL across all positions as the daily PnL proxy."""
        total = Decimal("0")
        for pos in positions.values():
            total += pos.realized_pnl.amount
        return total

    def _compute_available_margin(self) -> Decimal:
        """No margin source in PositionStore; return 0 (no-op for margin rules)."""
        return Decimal("0")

    def _now(self) -> datetime:
        if self._clock is not None:
            ts = self._clock.now()  # domain Timestamp: nanoseconds since epoch
            return datetime.fromtimestamp(ts.value / 1_000_000_000, tz=UTC)
        return datetime.now(UTC)

    def _on_risk_deny(self, command: PlaceOrderCommand, check: RiskCheckResult | Any) -> None:
        reason = getattr(check, "reason", None) or "risk denied"
        breach = RiskBreached(
            timestamp=self._now(),
            correlation_id=command.correlation_id.value,
            source=ComponentId(value="execution-engine"),
            level=RiskLevel.CRITICAL,
            reason=reason,
            instrument_id=command.instrument_id,
        )
        self._audit(breach)
        if self._bus is not None:
            self._bus.publish(breach)

    def _apply_oms(self, order: Order) -> None:
        self._store.upsert(order)
        if self._position_store is not None and order.status is OrderStatus.FILLED:
            PositionManager(self._position_store).apply(order)

    def _publish_success(self, order: Order) -> None:
        ts = self._now()
        corr = order.correlation_id.value if isinstance(order.correlation_id, CorrelationId) else None
        placed = OrderPlaced(
            timestamp=ts,
            correlation_id=corr,
            source=ComponentId(value="execution-engine"),
            order_id=order.order_id,
            instrument_id=order.instrument_id,
            side=order.side,
            quantity=order.quantity,
        )
        self._audit(placed)
        if self._bus is not None:
            self._bus.publish(placed)

        if order.status is OrderStatus.FILLED:
            filled = order.filled_quantity if order.filled_quantity.value else order.quantity
            avg = order.price
            if avg is None:
                return
            fill_event = OrderFilled(
                timestamp=ts,
                correlation_id=corr,
                source=ComponentId(value="execution-engine"),
                order_id=order.order_id,
                instrument_id=order.instrument_id,
                side=order.side,
                filled_qty=filled if isinstance(filled, Quantity) else order.quantity,
                avg_price=avg,
            )
            self._audit(fill_event)
            if self._bus is not None:
                self._bus.publish(fill_event)


class _TradingCacheStore:
    """Adapt TradingCache to OrderStore without depending on OMS layout."""

    def __init__(self, cache: Any) -> None:
        self._cache = cache
        self._by_corr: dict[str, Order] = {}

    def upsert(self, order: Order) -> None:
        self._cache.set_order(order)
        self._by_corr[str(order.correlation_id.value)] = order

    def get(self, order_id: OrderId) -> Order | None:
        return self._cache.get_order(order_id)

    def get_by_correlation(self, correlation_id: CorrelationId) -> Order | None:
        return self._by_corr.get(str(correlation_id.value))

    def all_orders(self) -> list[Order]:
        snap = self._cache.snapshot()
        return list(snap.get("orders", {}).values())
