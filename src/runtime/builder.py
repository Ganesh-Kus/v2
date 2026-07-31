"""RuntimeBuilder — typed composition root for all trading modes."""

from __future__ import annotations

from typing import Any

from application.analytics.feature_pipeline import FeaturePipeline
from application.execution.execution_engine import ExecutionEngine
from application.execution.fill_sources import (
    BrokerFillSource,
    PaperFillSource,
    ReplayFillSource,
    SimulatedFillSource,
)
from application.execution.order_store import InMemoryOrderStore
from application.execution.protocols import FillSource, IdempotencyGuard, OrderStore
from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache
from application.risk.risk_manager import RiskManager
from application.risk.rules import (
    DailyLossRule,
    NotionalRule,
    OrderRateRule,
    OrderSizeRule,
    PositionLimitRule,
)
from application.strategy.strategy_engine import StrategyEngine
from config.schema import Environment
from domain.ports import Clock, MessageBusPort
from domain.ports.message_log import MessageLog
from domain.reconciliation import ReconciliationEngine
from infrastructure.clock import FakeClock, SystemClock
from infrastructure.idempotency import IdempotencyGuard as InMemoryIdempotencyGuard
from infrastructure.message_bus.bus import MessageBus
from infrastructure.observability.execution import execution_metrics, execution_tracing
from runtime.idempotency import EngineIdempotency


class RuntimeBuilder:
    """Typed builder for Runtime with mode-specific wiring."""

    def __init__(self) -> None:
        self._environment = None
        self._clock: Clock | None = None
        self._bus: MessageBusPort | None = None
        self._message_log: MessageLog | None = None
        self._order_store: OrderStore | None = None
        self._position_store: Any | None = None
        self._quote_store: Any | None = None
        self._fill_source: FillSource | None = None
        self._risk_manager: RiskManager | None = None
        self._audit_sink: Any | None = None
        self._execution_engine: ExecutionEngine | None = None
        self._reconciliation_engine: ReconciliationEngine | None = None
        self._strategy_engine: StrategyEngine | None = None
        self._feature_pipeline: FeaturePipeline | None = None
        self._trading_cache: TradingCache | None = None
        self._position_manager: PositionManager | None = None
        self._idempotency_guard: IdempotencyGuard | None = None
        self._broker_adapter: Any | None = None
        self._mode: str = "backtest"

    # ── Configuration ────────────────────────────────────────────────────────

    def with_environment(self, env: str) -> RuntimeBuilder:
        self._environment = env
        self._mode = str(getattr(env, "value", env)).lower()
        self._execution_engine = None
        return self

    def with_clock(self, clock: Clock) -> RuntimeBuilder:
        self._clock = clock
        return self

    def with_message_bus(self, bus: MessageBusPort) -> RuntimeBuilder:
        self._bus = bus
        return self

    def with_message_log(self, log: MessageLog) -> RuntimeBuilder:
        self._message_log = log
        return self

    def with_order_store(self, store: OrderStore) -> RuntimeBuilder:
        self._order_store = store
        return self

    def with_position_store(self, store: Any) -> RuntimeBuilder:
        self._position_store = store
        return self

    def with_quote_store(self, store: Any) -> RuntimeBuilder:
        self._quote_store = store
        return self

    def with_fill_source(self, source: FillSource) -> RuntimeBuilder:
        self._fill_source = source
        self._execution_engine = None
        return self

    def with_risk_manager(self, risk: RiskManager) -> RuntimeBuilder:
        self._risk_manager = risk
        return self

    def with_audit_sink(self, sink: Any) -> RuntimeBuilder:
        self._audit_sink = sink
        return self

    def with_broker_adapter(self, adapter: Any) -> RuntimeBuilder:
        self._broker_adapter = adapter
        return self

    # ── Mode-specific presets ────────────────────────────────────────────────

    def as_backtest(self, bars: list[Any] | None = None) -> RuntimeBuilder:
        """BACKTEST mode: SimulatedFillSource + FakeClock + InMemory stores."""
        self._mode = "backtest"
        self._environment = Environment.BACKTEST
        self._execution_engine = None
        self._clock = FakeClock()
        self._bus = MessageBus()
        self._order_store = InMemoryOrderStore()
        self._trading_cache = TradingCache()
        self._fill_source = SimulatedFillSource()
        self._risk_manager = self._default_risk_manager()
        self._audit_sink = None  # No audit in backtest
        self._position_manager = PositionManager(self._trading_cache)
        self._idempotency_guard = EngineIdempotency(InMemoryIdempotencyGuard())
        return self

    def as_replay(self, message_log: MessageLog) -> RuntimeBuilder:
        """REPLAY mode: ReplayFillSource + FakeClock + recorded fills."""
        self._mode = "replay"
        self._environment = Environment.REPLAY
        self._execution_engine = None
        self._clock = FakeClock()
        self._bus = MessageBus(message_log=message_log)
        self._message_log = message_log
        self._order_store = InMemoryOrderStore()
        self._trading_cache = TradingCache()
        self._fill_source = ReplayFillSource()
        self._risk_manager = self._default_risk_manager()
        self._audit_sink = None
        self._position_manager = PositionManager(self._trading_cache)
        self._idempotency_guard = EngineIdempotency(InMemoryIdempotencyGuard())
        return self

    def as_paper(self, broker_adapter: Any = None) -> RuntimeBuilder:
        """PAPER mode: broker-free PaperFillSource + SystemClock.

        ``broker_adapter`` remains accepted for source compatibility, but is
        intentionally ignored so a live-capable gateway cannot enter paper
        order execution through this alternate composition path.
        """
        self._mode = "paper"
        self._environment = Environment.PAPER
        self._execution_engine = None
        self._clock = SystemClock()
        self._bus = MessageBus()
        self._order_store = InMemoryOrderStore()
        self._trading_cache = TradingCache()

        self._fill_source = PaperFillSource()
        self._risk_manager = self._default_risk_manager()
        self._audit_sink = None
        self._position_manager = PositionManager(self._trading_cache)
        self._idempotency_guard = EngineIdempotency(InMemoryIdempotencyGuard())
        self._broker_adapter = None
        return self

    def as_live(self, broker_adapter: Any) -> RuntimeBuilder:
        """LIVE mode: BrokerFillSource + SystemClock + real broker."""
        self._mode = "live"
        self._environment = Environment.LIVE
        self._execution_engine = None
        self._clock = SystemClock()
        self._bus = MessageBus()
        self._order_store = InMemoryOrderStore()
        self._trading_cache = TradingCache()
        self._fill_source = BrokerFillSource(adapter=broker_adapter)
        self._risk_manager = self._default_risk_manager()
        self._audit_sink = None  # Would inject real audit sink in production
        self._position_manager = PositionManager(self._trading_cache)
        self._idempotency_guard = EngineIdempotency(InMemoryIdempotencyGuard())
        self._broker_adapter = broker_adapter
        return self

    def _default_risk_manager(self) -> RiskManager:
        return RiskManager(rules=[
            PositionLimitRule(max_qty=10000),
            OrderSizeRule(max_qty=1000),
            DailyLossRule(max_loss=50000),
            OrderRateRule(max_orders=100),
            NotionalRule(max_notional=10000000),
        ])

    def build(self) -> Runtime:
        """Build and validate the runtime."""
        if self._environment is not None and self._fill_source is None:
            raise ValueError(
                "environment-only builder configuration is incomplete; use as_backtest(), "
                "as_replay(), as_paper(), or as_live()"
            )
        if self._mode == "paper":
            # Enforce paper isolation before wiring the engine: callers cannot
            # reintroduce a live fill source through with_fill_source().
            self._broker_adapter = None
            self._fill_source = PaperFillSource()

        # Wire core components
        if self._execution_engine is None:
            self._execution_engine = ExecutionEngine(
                fill_source=self._fill_source,
                risk_manager=self._risk_manager,
                idempotency_guard=self._idempotency_guard,
                order_store=self._order_store,
                position_store=self._trading_cache,  # TradingCache implements PositionStore
                quote_store=self._trading_cache,     # TradingCache implements QuoteStore
                message_bus=self._bus,
                clock=self._clock,
                audit_sink=self._audit_sink,
                metrics=execution_metrics,
                tracing=execution_tracing,
            )

        if self._reconciliation_engine is None:
            self._reconciliation_engine = ReconciliationEngine()

        if self._strategy_engine is None:
            self._strategy_engine = StrategyEngine(bus=self._bus)

        if self._feature_pipeline is None:
            self._feature_pipeline = FeaturePipeline(bus=self._bus)

        broker_adapter = None if self._mode == "paper" else self._broker_adapter
        return Runtime(
            environment=self._environment,
            clock=self._clock,
            bus=self._bus,
            cache=self._trading_cache,
            execution_engine=self._execution_engine,
            risk=self._risk_manager,
            lifecycle=None,  # Would be set by startup.py
            fill_source=self._fill_source,
            environment_frozen=False,
            broker_adapter=broker_adapter,
            strategy_engine=self._strategy_engine,
            feature_pipeline=self._feature_pipeline,
            reconciliation_engine=self._reconciliation_engine,
            position_manager=self._position_manager,
        )


class Runtime:
    """Composition root holding all wired components."""

    def __init__(
        self,
        *,
        environment: str,
        clock: Clock,
        bus: MessageBusPort,
        cache: TradingCache,
        execution_engine: ExecutionEngine,
        risk: RiskManager,
        lifecycle: Any,
        fill_source: FillSource,
        environment_frozen: bool,
        broker_adapter: Any | None,
        strategy_engine: StrategyEngine,
        feature_pipeline: FeaturePipeline,
        reconciliation_engine: ReconciliationEngine,
        position_manager: PositionManager,
    ) -> None:
        self.environment = environment
        self.clock = clock
        self.bus = bus
        self.cache = cache
        self.execution_engine = execution_engine
        self.risk = risk
        self.lifecycle = lifecycle
        self.fill_source = fill_source
        self.environment_frozen = environment_frozen
        self.broker_adapter = broker_adapter
        self.strategy_engine = strategy_engine
        self.feature_pipeline = feature_pipeline
        self.reconciliation_engine = reconciliation_engine
        self.position_manager = position_manager