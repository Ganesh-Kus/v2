"""ExecutionEngine branch contract tests — closes the execution/engine.py gaps (F12, D-18).

Extends wse/test_execution_engine.py with the uncovered branches: kill-switch
trip (risk activation + open-order cancel), reconcile with broker positions and
position-cache fallback, idempotency release-on-error, ACK-not-FILLED orders
never touching positions, empty-reason risk denial, and str-key order lookups.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradex_v3.domain import (
    CorrelationId,
    Equity,
    Money,
    Order,
    OrderId,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    Price,
    Quantity,
    TimeInForce,
)
from tradex_v3.domain.errors import OrderRejectedError, OrderSubmissionUnknownError
from tradex_v3.execution.engine import (
    ExecutionEngine,
    MemoryIdempotencyGuard,
    RiskCheckResult,
)
from tradex_v3.execution.fill_sources import BrokerFillSource
from tradex_v3.execution.reconciliation import DriftSeverity
from tradex_v3.execution.trading_cache import TradingCache


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request(correlation_id: CorrelationId | None = None) -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        correlation_id=correlation_id,
    )


def _order(
    order_id: str = "o-1",
    status: OrderStatus = OrderStatus.ACK,
) -> Order:
    return Order(
        order_id=OrderId(value=order_id),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        status=status,
    )


def _position(quantity: int = 10) -> Position:
    return Position(
        instrument=_eq(),
        quantity=Quantity(value=Decimal(quantity)),
        avg_price=Price(value=Decimal("100")),
        realized_pnl=Money(amount=Decimal("0"), currency="INR"),
        unrealized_pnl=Money(amount=Decimal("0"), currency="INR"),
    )


class _AckFillSource:
    """Returns an ACK shell (like BrokerFillSource for an ack-only adapter)."""

    def submit(self, request: OrderRequest) -> Order:
        return _order()

    def cancel(self, order_id: OrderId) -> None: ...


class _FailingFillSource:
    """Pre-boundary failure: release() should allow a safe retry."""

    submission_boundary_crossed = False

    def __init__(self) -> None:
        self.calls = 0

    def submit(self, request: OrderRequest) -> Order:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("venue down")
        return _order(status=OrderStatus.FILLED)

    def cancel(self, order_id: OrderId) -> None: ...


class _SpyFillSource:
    def __init__(self) -> None:
        self.cancelled: list[OrderId] = []

    def submit(self, request: OrderRequest) -> Order:
        return _order(status=OrderStatus.FILLED)

    def cancel(self, order_id: OrderId) -> None:
        self.cancelled.append(order_id)


class _KillSwitchRisk:
    def __init__(self) -> None:
        self.reasons: list[str] = []

    def check_order(self, request: OrderRequest, context: object = None) -> RiskCheckResult:
        return RiskCheckResult(approved=True)

    def activate_kill_switch(self, reason: str) -> None:
        self.reasons.append(reason)


# ---------------------------------------------------------------------------
# Kill switch (F12)
# ---------------------------------------------------------------------------


def test_trip_kill_switch_activates_risk_and_cancels_open_orders() -> None:
    risk = _KillSwitchRisk()
    fill = _SpyFillSource()
    engine = ExecutionEngine(fill_source=fill, risk_manager=risk)
    engine._store.upsert(_order("open-1", status=OrderStatus.ACK))  # noqa: SLF001
    engine._store.upsert(_order("open-2", status=OrderStatus.PENDING))  # noqa: SLF001
    engine._store.upsert(_order("done-1", status=OrderStatus.FILLED))  # noqa: SLF001

    engine.trip_kill_switch(reason="manual halt")
    assert risk.reasons == ["manual halt"]
    # Terminal orders are not re-cancelled; the two open ones are.
    assert set(fill.cancelled) == {OrderId(value="open-1"), OrderId(value="open-2")}


# ---------------------------------------------------------------------------
# Reconcile — position paths + position-cache fallback (F25)
# ---------------------------------------------------------------------------


def test_reconcile_positions_compares_local_vs_broker() -> None:
    engine = ExecutionEngine(fill_source=_SpyFillSource())
    local = _position(quantity=10)
    broker = _position(quantity=15)
    drifts = engine.reconcile(broker_positions=[broker], local_positions=[local])
    assert len(drifts) == 1
    assert drifts[0].kind == "position"
    assert drifts[0].severity is DriftSeverity.HIGH


def test_reconcile_positions_falls_back_to_position_cache() -> None:
    cache = TradingCache()
    cache.set_position(_position(quantity=10))
    engine = ExecutionEngine(fill_source=_SpyFillSource(), position_cache=cache)
    drifts = engine.reconcile(broker_positions=[])
    assert len(drifts) == 1
    assert "missing broker position" in drifts[0].reason


def test_reconcile_matches_positions_when_identical() -> None:
    engine = ExecutionEngine(fill_source=_SpyFillSource())
    pos = _position(quantity=10)
    assert engine.reconcile(broker_positions=[pos], local_positions=[pos]) == []


def test_reconcile_combines_orders_and_positions() -> None:
    engine = ExecutionEngine(fill_source=_SpyFillSource())
    engine._store.upsert(_order("o-1", status=OrderStatus.ACK))  # noqa: SLF001
    drifts = engine.reconcile(broker_orders=[], broker_positions=[_position(quantity=15)])
    kinds = sorted(d.kind for d in drifts)
    assert kinds == ["order", "position"]


# ---------------------------------------------------------------------------
# Idempotency — release on error + guard semantics (D-18)
# ---------------------------------------------------------------------------


def test_pre_boundary_fill_failure_releases_for_retry() -> None:
    fill = _FailingFillSource()
    engine = ExecutionEngine(fill_source=fill)
    corr = CorrelationId(value="00000000-0000-0000-0000-0000000000aa")
    with pytest.raises(RuntimeError, match="venue down"):
        engine.submit(_request(correlation_id=corr))
    receipt = engine.submit(_request(correlation_id=corr))
    assert fill.calls == 2
    assert receipt.status is OrderStatus.FILLED


def test_live_boundary_failure_is_unknown_and_not_retryable() -> None:
    class _FailingBroker:
        def submit_order(self, request: OrderRequest) -> OrderId:
            raise RuntimeError("transport failed after send")

        def cancel_order(self, order_id: OrderId) -> None:
            pass

    engine = ExecutionEngine(fill_source=BrokerFillSource(_FailingBroker()))
    corr = CorrelationId(value="00000000-0000-0000-0000-0000000000ab")
    with pytest.raises(OrderSubmissionUnknownError, match="outcome is unknown"):
        engine.submit(_request(correlation_id=corr))
    with pytest.raises(RuntimeError, match="already reserved"):
        engine.submit(_request(correlation_id=corr))


def test_memory_guard_rejects_duplicate_reservation() -> None:
    guard = MemoryIdempotencyGuard()
    corr = CorrelationId(value="reserved-1")
    assert guard.check_and_reserve(corr) is None
    with pytest.raises(RuntimeError, match="already reserved"):
        guard.check_and_reserve(corr)


def test_memory_guard_release_clears_reservation() -> None:
    guard = MemoryIdempotencyGuard()
    corr = CorrelationId(value="rel-1")
    assert guard.check_and_reserve(corr) is None
    guard.release(corr)
    # After release the same id can be reserved again (no duplicate short-circuit).
    assert guard.check_and_reserve(corr) is None


def test_memory_guard_duplicate_returns_recorded_result() -> None:
    guard = MemoryIdempotencyGuard()
    corr = CorrelationId(value="rec-1")
    guard.check_and_reserve(corr)
    guard.record_result(corr, {"ok": True})
    prior = guard.check_and_reserve(corr)
    assert prior is not None and prior.result == {"ok": True}


# ---------------------------------------------------------------------------
# Order status handling + risk edge cases (D-18)
# ---------------------------------------------------------------------------


def test_ack_order_never_applies_position() -> None:
    applied: list[Order] = []

    class _RecordingPM:
        def apply(self, order: Order) -> None:
            applied.append(order)

    engine = ExecutionEngine(fill_source=_AckFillSource(), position_manager=_RecordingPM())
    receipt = engine.submit(_request())
    assert receipt.status is OrderStatus.ACK
    # ACK (not FILLED) must never reach the position manager.
    assert applied == []


def test_risk_deny_with_empty_reason_uses_default() -> None:
    class _Deny:
        def check_order(self, request: OrderRequest, context: object = None) -> RiskCheckResult:
            return RiskCheckResult(approved=False)

    engine = ExecutionEngine(fill_source=_SpyFillSource(), risk_manager=_Deny())
    with pytest.raises(OrderRejectedError) as excinfo:
        engine.submit(_request())
    assert "risk denied" in str(excinfo.value)


def test_order_store_get_accepts_str_key() -> None:
    engine = ExecutionEngine(fill_source=_SpyFillSource())
    engine._store.upsert(_order("o-str-1", status=OrderStatus.FILLED))  # noqa: SLF001
    assert engine.get_order("o-str-1") is not None  # type: ignore[arg-type]
    assert engine.get_order(OrderId(value="o-str-1")) is not None
