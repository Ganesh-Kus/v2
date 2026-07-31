"""RuntimeFactory.build — paper profile wires engine + PAPER environment."""

from __future__ import annotations

from pathlib import Path
from decimal import Decimal
from uuid import uuid4

from application.execution import ExecutionEngine
from application.execution.fill_sources import BrokerFillSource
from domain.commands import PlaceOrderCommand
from domain.enums import OrderSide, OrderStatus, OrderType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, Price, Quantity
from config.loader import load_config
from config.schema import Environment
from runtime.builder import RuntimeBuilder
from runtime.factory import RuntimeFactory
from runtime.runtime import Runtime
from infrastructure.observability.execution import (
    OpenTelemetryExecutionTracing,
    PrometheusExecutionMetrics,
)

_CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def test_build_paper_config_engine_present() -> None:
    config = load_config(_CONFIG_DIR, profile="paper")
    runtime = RuntimeFactory.build(config)

    assert isinstance(runtime, Runtime)
    assert isinstance(runtime.execution_engine, ExecutionEngine)
    assert runtime.environment is Environment.PAPER
    assert runtime.risk is not None
    assert runtime.bus is not None
    assert runtime.cache is not None
    assert runtime.lifecycle is not None
    assert runtime.fill_source is not None
    assert runtime.clock is not None
    assert runtime.broker_adapter is None
    assert isinstance(runtime.execution_engine._metrics, PrometheusExecutionMetrics)
    assert isinstance(runtime.execution_engine._tracing, OpenTelemetryExecutionTracing)


def test_paper_factory_ignores_injected_live_adapter() -> None:
    class LiveAdapter:
        def submit_order(self, command):
            raise AssertionError("paper runtime must not expose live order mutators")

    config = load_config(_CONFIG_DIR, profile="paper")
    runtime = RuntimeFactory.build(config, broker_adapter=LiveAdapter())
    assert runtime.broker_adapter is None
    assert getattr(runtime.fill_source, "_gateway", None) is None


def test_paper_builder_ignores_injected_live_adapter() -> None:
    class LiveAdapter:
        def submit_order(self, command):
            raise AssertionError("paper runtime must not expose live order mutators")

    runtime = RuntimeBuilder().as_paper(broker_adapter=LiveAdapter()).build()
    assert runtime.broker_adapter is None
    assert getattr(runtime.fill_source, "_gateway", None) is None


def test_paper_builder_clears_adapter_added_after_mode_selection() -> None:
    class LiveAdapter:
        def submit_order(self, command):
            raise AssertionError("paper runtime must not expose live order mutators")

    runtime = RuntimeBuilder().as_paper().with_broker_adapter(LiveAdapter()).build()
    assert runtime.broker_adapter is None
    assert getattr(runtime.fill_source, "_gateway", None) is None


def test_builder_presets_bind_environment() -> None:
    assert RuntimeBuilder().as_backtest().build().environment is Environment.BACKTEST
    assert RuntimeBuilder().as_replay(message_log=__import__("infrastructure.message_log", fromlist=["MessageLog"]).MessageLog(":memory:")).build().environment is Environment.REPLAY
    assert RuntimeBuilder().as_paper().build().environment is Environment.PAPER


def test_reusing_builder_cannot_keep_live_engine_in_paper_mode() -> None:
    class LiveAdapter:
        def submit_order(self, command):
            raise AssertionError("reused paper engine must not call live order mutators")

    builder = RuntimeBuilder().as_live(LiveAdapter())
    live_runtime = builder.build()
    assert live_runtime.environment is Environment.LIVE
    paper_runtime = builder.as_paper().build()
    assert paper_runtime.environment is Environment.PAPER
    assert getattr(paper_runtime.fill_source, "_gateway", None) is None
    command = PlaceOrderCommand(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("1")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        correlation_id=CorrelationId(value=uuid4()),
    )
    order = paper_runtime.execution_engine.submit(command)
    assert order is not None
    assert order.status is OrderStatus.FILLED


def test_paper_builder_replaces_injected_live_fill_source_before_engine_wiring() -> None:
    class LiveAdapter:
        def submit_order(self, command):
            raise AssertionError("paper engine must not call live order mutators")

    runtime = (
        RuntimeBuilder()
        .as_paper()
        .with_fill_source(BrokerFillSource(adapter=LiveAdapter()))
        .build()
    )
    command = PlaceOrderCommand(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("1")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        correlation_id=CorrelationId(value=uuid4()),
    )
    order = runtime.execution_engine.submit(command)
    assert order is not None
    assert order.status is OrderStatus.FILLED


def test_profiles_load_for_all_modes() -> None:
    expected = {
        "replay": Environment.REPLAY,
        "backtest": Environment.BACKTEST,
        "paper": Environment.PAPER,
        "live": Environment.LIVE,
    }
    for profile, env in expected.items():
        cfg = load_config(_CONFIG_DIR, profile=profile)
        assert cfg.environment is env
        rt = RuntimeFactory.build(cfg)
        assert rt.environment is env
