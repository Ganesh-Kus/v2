"""WS-E contract tests: ExecutionEngine spine (F12, D-18)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradex_v3.domain import (
    CorrelationId,
    Equity,
    Order,
    OrderId,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    Price,
    Quantity,
)
from tradex_v3.domain.errors import OrderRejectedError
from tradex_v3.execution.engine import ExecutionEngine, RiskCheckResult
from tradex_v3.execution.fill_sources import SimulatedFillSource
from tradex_v3.execution.position_manager import PositionManager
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


class _SpyFillSource:
    def __init__(self) -> None:
        self.calls = 0
        self.cancelled: list[OrderId] = []
        self._sim = SimulatedFillSource()

    def submit(self, request: OrderRequest) -> Order:
        self.calls += 1
        return self._sim.submit(request)

    def cancel(self, order_id: OrderId) -> None:
        self.cancelled.append(order_id)


class _DenyingRisk:
    def check_order(self, request: OrderRequest, context: object = None) -> RiskCheckResult:
        return RiskCheckResult(approved=False, reason="position limit breached")


class _ApprovingRisk:
    def check_order(self, request: OrderRequest, context: object = None) -> RiskCheckResult:
        return RiskCheckResult(approved=True)


def test_submit_fills_and_returns_receipt() -> None:
    fill = _SpyFillSource()
    engine = ExecutionEngine(fill_source=fill)
    receipt = engine.submit(_request())
    assert receipt.order_id.value.startswith("sim-")
    assert receipt.status is OrderStatus.FILLED
    order = engine.get_order(receipt.order_id)
    assert order is not None and order.filled_quantity.value == 10


def test_risk_deny_raises_and_fill_source_not_invoked() -> None:
    fill = _SpyFillSource()
    engine = ExecutionEngine(fill_source=fill, risk_manager=_DenyingRisk())
    with pytest.raises(OrderRejectedError):
        engine.submit(_request())
    assert fill.calls == 0


def test_approving_risk_allows_submit() -> None:
    fill = _SpyFillSource()
    engine = ExecutionEngine(fill_source=fill, risk_manager=_ApprovingRisk())
    receipt = engine.submit(_request())
    assert receipt.status is OrderStatus.FILLED
    assert fill.calls == 1


def test_idempotency_dedupes_by_correlation_id() -> None:
    fill = _SpyFillSource()
    engine = ExecutionEngine(fill_source=fill)
    corr = CorrelationId(value="00000000-0000-0000-0000-000000000001")
    first = engine.submit(_request(correlation_id=corr))
    second = engine.submit(_request(correlation_id=corr))
    assert first == second
    assert fill.calls == 1


def test_filled_order_applies_position() -> None:
    cache = TradingCache()
    engine = ExecutionEngine(
        fill_source=SimulatedFillSource(),
        position_manager=PositionManager(cache),
    )
    receipt = engine.submit(_request())
    assert cache.get_position(_eq()).quantity.value == 10
    assert engine.get_order(receipt.order_id).filled_quantity.value == 10


def test_cancel_delegates_to_fill_source() -> None:
    fill = _SpyFillSource()
    engine = ExecutionEngine(fill_source=fill)
    engine.cancel(OrderId(value="o-1"))
    assert fill.cancelled == [OrderId(value="o-1")]


def test_order_store_persists_across_submits() -> None:
    engine = ExecutionEngine(fill_source=SimulatedFillSource())
    engine.submit(_request())
    engine.submit(_request())
    assert len(engine.all_orders()) == 2
