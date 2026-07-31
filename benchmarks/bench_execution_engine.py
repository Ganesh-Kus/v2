"""Baseline perf benchmarks for hot paths (Phase 5).

Opt-in only — not part of `pytest tests/`. Run with:
    pytest benchmarks/ --benchmark-only -q

No assertions on absolute ops/sec (environment-dependent); pytest-benchmark
reports the numbers. Each benchmarked closure still asserts basic correctness
so a regression that breaks the hot path fails loudly, not just slowly.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from application.execution.execution_engine import ExecutionEngine
from application.execution.fill_sources import PaperFillSource, SimulatedFillSource
from application.execution.order_store import InMemoryOrderStore
from application.execution.protocols import RiskCheckResult
from application.oms.trading_cache import TradingCache
from domain.commands import PlaceOrderCommand
from domain.entities import Order, Position
from domain.enums import OrderSide, OrderStatus, OrderType, TimeInForce
from domain.value_objects import (
    CorrelationId,
    InstrumentId,
    Money,
    OrderId,
    Price,
    Quantity,
)
from infrastructure.message_bus.bus import MessageBus
from plugins.brokers.paper.gateway import PaperGateway


def _make_command() -> PlaceOrderCommand:
    return PlaceOrderCommand(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("2500")),
        time_in_force=TimeInForce.DAY,
        correlation_id=CorrelationId(value=uuid4()),
    )


class _ApproveRisk:
    """Permissive risk manager — approves everything, no I/O."""

    def check_order(self, command: PlaceOrderCommand, context: object | None = None) -> RiskCheckResult:
        return RiskCheckResult(approved=True)


class _PassthroughIdempotency:
    """No dedup — every submit runs the full path (mirrors test_execution.py)."""

    def check_and_reserve(self, correlation_id: CorrelationId) -> None:
        return None

    def record_result(self, correlation_id: CorrelationId, result: object) -> None:
        return None


# ---------------------------------------------------------------------------
# 1. ExecutionEngine.submit() — SimulatedFillSource, no I/O
# ---------------------------------------------------------------------------

def test_bench_submit_simulated(benchmark) -> None:
    engine = ExecutionEngine(
        fill_source=SimulatedFillSource(),
        risk_manager=_ApproveRisk(),
        idempotency_guard=_PassthroughIdempotency(),
        order_store=InMemoryOrderStore(),
    )

    def run() -> Order | None:
        return engine.submit(_make_command())

    order = benchmark(run)
    assert order is not None
    assert order.status is OrderStatus.FILLED


# ---------------------------------------------------------------------------
# 2. ExecutionEngine.submit() — PaperFillSource + in-memory PaperGateway
#    (no network I/O; PaperConnection is pure in-process state — see
#    src/plugins/brokers/paper/connection.py)
# ---------------------------------------------------------------------------

def test_bench_submit_paper(benchmark) -> None:
    gateway = PaperGateway(starting_cash=Money(amount=Decimal("10000000"), currency="INR"))
    engine = ExecutionEngine(
        fill_source=PaperFillSource(gateway=gateway),
        risk_manager=_ApproveRisk(),
        idempotency_guard=_PassthroughIdempotency(),
        order_store=InMemoryOrderStore(),
    )

    def run() -> Order | None:
        return engine.submit(_make_command())

    order = benchmark(run)
    assert order is not None
    assert order.status is OrderStatus.FILLED


# ---------------------------------------------------------------------------
# 3. MessageBus.publish() delivery to M subscribers — per-publish cost
# ---------------------------------------------------------------------------

class _BenchEvent:
    """Minimal message type — MessageBus dispatches on type(), no domain
    event fields needed to measure dispatch/delivery overhead."""


def test_bench_message_bus_publish(benchmark) -> None:
    bus = MessageBus()
    received: list[object] = []
    for _ in range(10):  # M subscribers fanned out per publish
        bus.subscribe(_BenchEvent, lambda msg: received.append(msg))

    benchmark(lambda: bus.publish(_BenchEvent()))
    assert bus.metrics.messages_published > 0
    assert bus.metrics.messages_failed == 0


# ---------------------------------------------------------------------------
# 4. TradingCache upsert/get — orders and positions
# ---------------------------------------------------------------------------

def _make_order(i: int) -> Order:
    return Order(
        order_id=OrderId(value=f"cache-bench-{i}"),
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("2500")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.FILLED,
        correlation_id=CorrelationId(value=uuid4()),
    )


def test_bench_trading_cache_order_upsert_get(benchmark) -> None:
    cache = TradingCache()
    order = _make_order(0)

    def run() -> Order | None:
        cache.set_order(order)
        return cache.get_order(order.order_id)

    result = benchmark(run)
    assert result is order


def test_bench_trading_cache_position_upsert_get(benchmark) -> None:
    cache = TradingCache()
    zero = Money(amount=Decimal("0"), currency="INR")
    position = Position(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        quantity=Quantity(value=Decimal("10")),
        avg_price=Price(value=Decimal("2500")),
        realized_pnl=zero,
        unrealized_pnl=zero,
    )

    def run() -> Position | None:
        cache.set_position(position)
        return cache.get_position(position.instrument_id)

    result = benchmark(run)
    assert result is position
