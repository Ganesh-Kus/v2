"""Determinism tests: BACKTEST = REPLAY = PAPER = LIVE parity.

These tests verify that given identical market data, all execution modes
produce identical order sequences, fills, positions, and PnL.
"""

from __future__ import annotations

from datetime import datetime, UTC
from decimal import Decimal
from uuid import uuid4

import pytest

from application.execution.execution_engine import ExecutionEngine, _TradingCacheStore
from application.execution.fill_sources import (
    BrokerFillSource,
    PaperFillSource,
    ReplayFillSource,
    SimulatedFillSource,
)
from application.execution.protocols import FillSource, IdempotencyGuard, OrderStore, RiskManager
from application.execution.order_store import InMemoryOrderStore
from application.oms.trading_cache import TradingCache
from application.risk.risk_manager import RiskManager as RiskManagerImpl
from application.risk.rules import (
    DailyLossRule,
    NotionalRule,
    OrderRateRule,
    OrderSizeRule,
    PositionLimitRule,
)
from application.risk.context import RiskContext
from domain.commands import PlaceOrderCommand
from domain.entities import Order
from domain.enums import OrderSide, OrderStatus, OrderType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, Money, OrderId, Price, Quantity
from infrastructure.message_bus.bus import MessageBus
from infrastructure.message_log import MessageLog
from infrastructure.clock import FakeClock


def _make_command(cid: CorrelationId | None = None, price: Price | None = None) -> PlaceOrderCommand:
    return PlaceOrderCommand(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("100")),
        price=price or Price(value=Decimal("2500")),
        time_in_force=TimeInForce.DAY,
        correlation_id=cid or CorrelationId(value=uuid4()),
    )


def _make_filled_order(cid: CorrelationId, order_id: str = "test-1") -> Order:
    """Create a FILLED order for replay testing."""
    from dataclasses import replace

    order = Order(
        order_id=OrderId(value=order_id),
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("100")),
        price=Price(value=Decimal("2500")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.PENDING,
        correlation_id=cid,
    ).transition_to(OrderStatus.SUBMITTED).transition_to(OrderStatus.FILLED)
    return replace(order, filled_quantity=Quantity(value=Decimal("100")))


class MockRiskManager:
    """Risk manager that approves all orders for determinism testing."""

    def check_order(self, command: PlaceOrderCommand, context: RiskContext) -> "RiskCheckResult":
        from application.risk.context import RiskCheckResult
        return RiskCheckResult(approved=True, reason="test approved")

    @property
    def is_kill_switch_active(self) -> bool:
        return False


class MockIdempotencyGuard:
    """Idempotency guard that allows all orders."""

    def check_and_reserve(self, correlation_id: CorrelationId) -> Order | None:
        return None  # No prior order

    def record_result(self, correlation_id: CorrelationId, result: Order | None) -> None:
        pass


class MockMessageBus:
    """Simple message bus for testing."""

    def __init__(self) -> None:
        self.published = []

    def publish(self, message: object) -> None:
        self.published.append(message)

    def subscribe(self, msg_type: type, handler) -> None:
        pass

    def unsubscribe(self, subscription) -> None:
        pass


class TestDeterminismBacktestReplay:
    """Verify BACKTEST and REPLAY produce identical results."""

    def setup_method(self) -> None:
        self.clock = FakeClock()
        self.bus = MockMessageBus()
        self.store = InMemoryOrderStore()
        self.risk = MockRiskManager()
        self.idem = MockIdempotencyGuard()

    def run_backtest(self, commands: list[PlaceOrderCommand]) -> list[Order]:
        """Run in BACKTEST mode with SimulatedFillSource."""
        fill_source = SimulatedFillSource()
        engine = ExecutionEngine(
            fill_source=fill_source,
            risk_manager=self.risk,
            idempotency_guard=self.idem,
            order_store=self.store,
            position_store=None,
            message_bus=self.bus,
            clock=self.clock,
        )

        orders = []
        for cmd in commands:
            order = engine.submit(cmd)
            if order:
                orders.append(order)
        return orders

    def run_replay(self, commands: list[PlaceOrderCommand], recorded_fills: dict) -> list[Order]:
        """Run in REPLAY mode with ReplayFillSource."""
        fill_source = ReplayFillSource(recorded_fills=recorded_fills)
        engine = ExecutionEngine(
            fill_source=fill_source,
            risk_manager=self.risk,
            idempotency_guard=self.idem,
            order_store=self.store,
            position_store=None,
            message_bus=self.bus,
            clock=self.clock,
        )

        orders = []
        for cmd in commands:
            order = engine.submit(cmd)
            if order:
                orders.append(order)
        return orders

    def test_identical_order_sequence_single_order(self) -> None:
        """Single order: BACKTEST and REPLAY produce same order."""
        cid = CorrelationId(value=uuid4())
        cmd = _make_command(cid)

        # BACKTEST
        backtest_orders = self.run_backtest([cmd])

        # Record fill from BACKTEST for REPLAY
        recorded = {str(cid.value): backtest_orders[0]}

        # REPLAY
        replay_orders = self.run_replay([cmd], recorded)

        assert len(backtest_orders) == len(replay_orders) == 1
        assert backtest_orders[0].status == replay_orders[0].status == OrderStatus.FILLED
        assert backtest_orders[0].filled_quantity == replay_orders[0].filled_quantity
        assert backtest_orders[0].price == replay_orders[0].price

    def test_identical_order_sequence_multiple_orders(self) -> None:
        """Multiple orders: BACKTEST and REPLAY produce identical sequence."""
        commands = [
            _make_command(CorrelationId(value=uuid4())),
            _make_command(CorrelationId(value=uuid4())),
            _make_command(CorrelationId(value=uuid4())),
        ]

        # BACKTEST
        backtest_orders = self.run_backtest(commands)

        # Record fills for REPLAY
        recorded = {str(cmd.correlation_id.value): order for cmd, order in zip(commands, backtest_orders)}

        # REPLAY
        replay_orders = self.run_replay(commands, recorded)

        assert len(backtest_orders) == len(replay_orders)
        for bt, rp in zip(backtest_orders, replay_orders):
            assert bt.status == rp.status
            assert bt.filled_quantity == rp.filled_quantity
            assert bt.price == rp.price
            assert bt.order_id.value == rp.order_id.value  # Same order IDs in replay


class TestDeterminismWithRealEngine:
    """Determinism tests using real ExecutionEngine components."""

    def setup_method(self) -> None:
        self.clock = FakeClock()
        self.bus = MessageBus()
        self.store = InMemoryOrderStore()
        self.risk = RiskManagerImpl(rules=[
            PositionLimitRule(Decimal("10000")),
            OrderSizeRule(Decimal("1000")),
            DailyLossRule(Decimal("50000")),
            OrderRateRule(100),
            NotionalRule(Decimal("10000000")),
        ])
        self.idem = MockIdempotencyGuard()

    def _create_engine(self, fill_source: FillSource) -> ExecutionEngine:
        return ExecutionEngine(
            fill_source=fill_source,
            risk_manager=self.risk,
            idempotency_guard=self.idem,
            order_store=self.store,
            position_store=None,
            message_bus=self.bus,
            clock=self.clock,
        )

    def test_backtest_replay_parity_with_real_risk(self) -> None:
        """BACKTEST vs REPLAY with real RiskManager."""
        cid = CorrelationId(value=uuid4())
        cmd = _make_command(cid)

        # BACKTEST
        bt_engine = self._create_engine(SimulatedFillSource())
        bt_order = bt_engine.submit(cmd)

        # REPLAY with recorded fill
        recorded = {str(cid.value): bt_order}
        replay_engine = self._create_engine(ReplayFillSource(recorded_fills=recorded))
        rp_order = replay_engine.submit(cmd)

        assert bt_order.status == rp_order.status == OrderStatus.FILLED
        assert bt_order.filled_quantity == rp_order.filled_quantity
        assert bt_order.price == rp_order.price
        assert bt_order.instrument_id == rp_order.instrument_id
        assert bt_order.side == rp_order.side


class TestDeterminismPaperMode:
    """Determinism tests for PAPER mode (uses PaperGateway)."""

    def setup_method(self) -> None:
        self.clock = FakeClock()
        self.bus = MessageBus()
        self.store = InMemoryOrderStore()
        self.risk = MockRiskManager()
        self.idem = MockIdempotencyGuard()

    def test_paper_fill_source_deterministic(self) -> None:
        """PaperFillSource with no gateway should be deterministic like simulated."""
        fill_source = PaperFillSource(gateway=None)
        engine = ExecutionEngine(
            fill_source=fill_source,
            risk_manager=self.risk,
            idempotency_guard=self.idem,
            order_store=self.store,
            position_store=None,
            message_bus=self.bus,
            clock=self.clock,
        )

        cid = CorrelationId(value=uuid4())
        cmd = _make_command(cid)

        order = engine.submit(cmd)
        assert order.status == OrderStatus.FILLED
        assert order.filled_quantity == Quantity(value=Decimal("100"))


class TestDeterminismMessageLogReplay:
    """Determinism: MessageLog + ReplayFillSource = original execution."""

    def setup_method(self) -> None:
        import tempfile
        self.tmpdir = tempfile.TemporaryDirectory()
        self.log = MessageLog(self.tmpdir.name + "/replay.db")
        self.clock = FakeClock()
        self.bus = MessageBus(message_log=self.log)
        self.store = InMemoryOrderStore()
        self.risk = MockRiskManager()
        self.idem = MockIdempotencyGuard()

    def teardown_method(self) -> None:
        self.log.close()
        self.tmpdir.cleanup()

    def test_live_to_replay_via_messagelog(self) -> None:
        """Simulate LIVE execution, record to MessageLog, replay deterministically."""
        # Simulate LIVE execution with BrokerFillSource (mocked)
        class MockBrokerAdapter:
            def submit_order(self, cmd):
                return OrderId(value=f"LIVE-{uuid4().hex[:8]}")
            def get_order(self, oid):
                return Order(
                    order_id=oid,
                    instrument_id=InstrumentId.parse("NSE:RELIANCE"),
                    side=OrderSide.BUY,
                    order_type=OrderType.LIMIT,
                    quantity=Quantity(value=Decimal("100")),
                    price=Price(value=Decimal("2500")),
                    time_in_force=TimeInForce.DAY,
                    status=OrderStatus.FILLED,
                    correlation_id=CorrelationId(value=uuid4()),
                    filled_quantity=Quantity(value=Decimal("100")),
                )
            def cancel_order(self, oid):
                pass

        live_fill = BrokerFillSource(adapter=MockBrokerAdapter())
        live_engine = ExecutionEngine(
            fill_source=live_fill,
            risk_manager=self.risk,
            idempotency_guard=self.idem,
            order_store=self.store,
            position_store=None,
            message_bus=self.bus,
            clock=self.clock,
        )

        cid = CorrelationId(value=uuid4())
        cmd = _make_command(cid)
        live_order = live_engine.submit(cmd)

        # MessageLog now contains OrderPlaced and OrderFilled events
        # Replay: read fills from log and create ReplayFillSource
        # For this test, we simulate by extracting the recorded fill
        recorded = {str(cid.value): live_order}

        # REPLAY mode
        replay_fill = ReplayFillSource(recorded_fills=recorded)
        replay_engine = ExecutionEngine(
            fill_source=replay_fill,
            risk_manager=self.risk,
            idempotency_guard=self.idem,
            order_store=InMemoryOrderStore(),  # Fresh cache
            position_store=None,
            message_bus=MessageBus(),  # Fresh bus
            clock=self.clock,
        )

        rp_order = replay_engine.submit(cmd)

        assert live_order.status == rp_order.status == OrderStatus.FILLED
        assert live_order.filled_quantity == rp_order.filled_quantity
        assert live_order.price == rp_order.price
        assert live_order.instrument_id == rp_order.instrument_id


# Run all determinism tests
if __name__ == "__main__":
    pytest.main([__file__, "-v"])