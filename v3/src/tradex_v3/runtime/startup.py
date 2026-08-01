"""Startup boot — fail-closed env gate, LIVE requires explicit enable (N9/N10, D-25)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tradex_v3.analytics.engine import AnalyticsEngine
from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.config.schema import AppConfig
from tradex_v3.domain.errors import SDKError
from tradex_v3.execution.engine import ExecutionEngine
from tradex_v3.execution.fill_sources import BrokerFillSource
from tradex_v3.execution.position_manager import PositionManager
from tradex_v3.execution.trading_cache import TradingCache
from tradex_v3.infra.bus import EventBus
from tradex_v3.runtime.calendar import NSETradingCalendar
from tradex_v3.sdk.session import TradingSession
from tradex_v3.strategy.scanner import ScannerEngine

_ALLOWED_ENVIRONMENTS = frozenset({"PAPER", "SANDBOX", "LIVE"})


@dataclass(frozen=True, slots=True)
class RuntimeContext:
    config: AppConfig
    session: TradingSession
    engine: ExecutionEngine
    bus: EventBus
    calendar: NSETradingCalendar
    broker: Any
    cache: TradingCache


def boot(config: AppConfig, *, broker: Any | None = None) -> RuntimeContext:
    """Fail-closed boot: unknown env or LIVE-without-enable raises ``SDKError``."""
    environment = config.environment.strip().upper()
    if environment not in _ALLOWED_ENVIRONMENTS:
        raise SDKError(f"unknown environment {config.environment!r} (allowed: PAPER/SANDBOX/LIVE)")
    if environment == "LIVE" and not config.live_enabled:
        raise SDKError("LIVE environment requires live_enabled=True (N9 fail-closed gate)")

    resolved = broker or PaperBroker()
    session = TradingSession(
        resolved,
        scanner_engine=ScannerEngine(resolved),
        analytics_engine=AnalyticsEngine(),
    )
    session.start()
    bus = EventBus()
    cache = TradingCache()
    engine = ExecutionEngine(
        fill_source=BrokerFillSource(resolved),
        position_manager=PositionManager(cache),
        position_cache=cache,
    )
    calendar = NSETradingCalendar()
    return RuntimeContext(
        config=config,
        session=session,
        engine=engine,
        bus=bus,
        calendar=calendar,
        broker=resolved,
        cache=cache,
    )


__all__ = ["RuntimeContext", "boot"]
