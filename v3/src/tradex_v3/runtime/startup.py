"""Startup boot — fail-closed env gate, LIVE requires explicit enable (N9/N10, D-25)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from tradex_v3.adapters.protocols import BrokerAdapter
from tradex_v3.analytics.engine import AnalyticsEngine
from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.brokers.upstox import UpstoxBroker
from tradex_v3.config.schema import AppConfig
from tradex_v3.domain.errors import SDKError
from tradex_v3.execution.engine import (
    DefaultRiskManager,
    ExecutionEngine,
    IdempotencyGuard,
    InMemoryOrderStore,
    OrderStore,
)
from tradex_v3.execution.fill_sources import BrokerFillSource
from tradex_v3.execution.position_manager import PositionManager
from tradex_v3.execution.sqlite_store import SQLiteIdempotencyGuard, SQLiteOrderStore
from tradex_v3.execution.trading_cache import TradingCache
from tradex_v3.infra.bus import EventBus
from tradex_v3.infra.idempotency import MemoryIdempotencyGuard
from tradex_v3.runtime.calendar import NSETradingCalendar
from tradex_v3.runtime.live import build_broker_from_env
from tradex_v3.sdk.session import TradingSession
from tradex_v3.strategy.scanner import ScannerEngine

_ALLOWED_ENVIRONMENTS = frozenset({"PAPER", "SANDBOX", "LIVE"})


def _broker_matches_config(config: AppConfig, broker: Any) -> bool:
    """Validate known broker identities while allowing custom adapters.

    Built-in adapters are checked by class. A custom injected adapter may expose
    ``provider`` or ``broker_id`` for an explicit identity check; otherwise its
    injection is treated as an intentional factory override and still must
    satisfy the runtime adapter contract at session start.
    """
    name = config.broker.name.strip().lower()
    if name == "paper":
        return isinstance(broker, PaperBroker)
    if isinstance(broker, DhanBroker):
        return name == "dhan"
    if isinstance(broker, UpstoxBroker):
        return name == "upstox"
    if not isinstance(broker, BrokerAdapter):
        return False
    identity = getattr(broker, "provider", getattr(broker, "broker_id", None))
    if identity is None:
        return False
    value = getattr(identity, "value", identity)
    return str(value).strip().lower() == name


@dataclass(frozen=True, slots=True)
class RuntimeContext:
    config: AppConfig
    session: TradingSession
    engine: ExecutionEngine
    bus: EventBus
    calendar: NSETradingCalendar
    broker: Any
    cache: TradingCache
    order_store: OrderStore | None = None
    idempotency_guard: IdempotencyGuard | None = None

    def close(self) -> None:
        """Stop the session and release optional durable runtime resources."""
        self.session.close()
        for resource in (self.order_store, self.idempotency_guard):
            close = getattr(resource, "close", None)
            if close is not None:
                close()


def boot(config: AppConfig, *, broker: Any | None = None) -> RuntimeContext:
    """Fail-closed boot: unknown env or LIVE-without-enable raises ``SDKError``."""
    environment = config.environment.strip().upper()
    broker_environment = config.broker.environment.strip().upper()
    if broker_environment != environment:
        raise SDKError(
            f"broker environment {config.broker.environment!r} does not match "
            f"runtime environment {config.environment!r}"
        )
    if environment not in _ALLOWED_ENVIRONMENTS:
        raise SDKError(f"unknown environment {config.environment!r} (allowed: PAPER/SANDBOX/LIVE)")
    if environment == "LIVE" and not config.live_enabled:
        raise SDKError("LIVE environment requires live_enabled=True (N9 fail-closed gate)")
    if environment == "LIVE" and config.broker.name.strip().lower() == "paper":
        raise SDKError("LIVE environment requires an explicitly injected non-paper broker")

    if broker is None:
        broker_name = config.broker.name.strip().lower()
        if broker_name == "paper":
            cache = TradingCache()
            resolved = PaperBroker(cache=cache, project_positions=False)
        else:
            try:
                try:
                    cache_ttl = float(os.environ.get("TRADEX_CACHE_TTL_SECONDS", "0"))
                except ValueError:
                    cache_ttl = 0.0
                resolved = build_broker_from_env(
                    broker_name,
                    expected_environment=environment,
                    allow_order_operations=config.live_orders_enabled,
                    cache_ttl_seconds=cache_ttl,
                )
            except Exception as exc:
                raise SDKError(
                    f"broker {config.broker.name!r} must be explicitly injected or "
                    "configured with provider credentials"
                ) from exc
            cache = TradingCache()
    else:
        if not _broker_matches_config(config, broker):
            raise SDKError(
                f"injected broker does not match configured broker {config.broker.name!r}"
            )
        resolved = broker
        if isinstance(resolved, PaperBroker):
            cache = resolved.trading_cache
            resolved.configure_runtime_cache(cache)
        else:
            cache = TradingCache()
        if environment in {"LIVE", "SANDBOX"}:
            set_order_operations_enabled = getattr(resolved, "set_order_operations_enabled", None)
            if set_order_operations_enabled is not None:
                set_order_operations_enabled(config.live_orders_enabled)

    order_store: OrderStore
    idempotency_guard: IdempotencyGuard
    if config.persistence.path is not None:
        durable_order_store: SQLiteOrderStore | None = None
        try:
            durable_order_store = SQLiteOrderStore(config.persistence.path)
            durable_idempotency = SQLiteIdempotencyGuard(config.persistence.path)
        except Exception:
            if durable_order_store is not None:
                durable_order_store.close()
            raise
        order_store = durable_order_store
        idempotency_guard = durable_idempotency
    else:
        order_store = InMemoryOrderStore()
        idempotency_guard = MemoryIdempotencyGuard()

    session = TradingSession(
        resolved,
        scanner_engine=ScannerEngine(resolved),
        analytics_engine=AnalyticsEngine(),
        live_orders_enabled=(environment not in {"LIVE", "SANDBOX"} or config.live_orders_enabled),
    )
    try:
        session.start()
        bus = EventBus()
        engine = ExecutionEngine(
            fill_source=BrokerFillSource(resolved),
            risk_manager=DefaultRiskManager(
                kill_switch_default=config.risk.kill_switch_default,
                max_order_notional=config.risk.max_order_notional,
                live_orders_enabled=(
                    environment not in {"LIVE", "SANDBOX"} or config.live_orders_enabled
                ),
            ),
            idempotency_guard=idempotency_guard,
            order_store=order_store,
            position_manager=PositionManager(cache),
            position_cache=cache,
            message_bus=bus,
        )
        session.bind_execution_engine(engine)
    except Exception:
        session.close()
        for resource in (order_store, idempotency_guard):
            close = getattr(resource, "close", None)
            if close is not None:
                close()
        raise
    calendar = NSETradingCalendar()
    return RuntimeContext(
        config=config,
        session=session,
        engine=engine,
        bus=bus,
        calendar=calendar,
        broker=resolved,
        cache=cache,
        order_store=order_store,
        idempotency_guard=idempotency_guard,
    )


__all__ = ["RuntimeContext", "boot"]
