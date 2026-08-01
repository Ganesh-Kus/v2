"""HealthCheck implementations for wired components.

Builds on ComponentHealth/ComponentState from health.py — no new status type.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

from domain.enums import ComponentState
from infrastructure.observability.health import ComponentHealth

if TYPE_CHECKING:
    from application.oms.trading_cache import TradingCache
    from domain.ports.clock import Clock
    from infrastructure.message_bus.bus import MessageBus

# Worst-first ordering for AggregateHealthCheck. ERROR/STOPPED outrank the
# "not started yet" states, which outrank RUNNING.
_SEVERITY = {
    ComponentState.RUNNING: 0,
    ComponentState.INITIALIZED: 1,
    ComponentState.UNINITIALIZED: 2,
    ComponentState.STOPPED: 3,
    ComponentState.ERROR: 4,
}


@runtime_checkable
class HealthCheck(Protocol):
    def check(self) -> ComponentHealth: ...


class MessageBusHealthCheck:
    """RUNNING while queue depth stays under warn_threshold of max_queue_size, else ERROR."""

    def __init__(self, bus: MessageBus, warn_threshold: float = 0.8) -> None:
        self._bus = bus
        self._warn_threshold = warn_threshold

    def check(self) -> ComponentHealth:
        depth = self._bus._inflight
        capacity = self._bus.max_queue_size
        ratio = depth / capacity if capacity else 0.0
        state = ComponentState.RUNNING if ratio < self._warn_threshold else ComponentState.ERROR
        return ComponentHealth(
            component_id="message_bus",
            state=state,
            metrics={"queue_depth": depth, "max_queue_size": capacity, "ratio": ratio},
        )


class CacheHealthCheck:
    """RUNNING always — TradingCache has no staleness timestamp to check yet."""

    def __init__(self, cache: TradingCache) -> None:
        self._cache = cache

    def check(self) -> ComponentHealth:
        snapshot = self._cache.snapshot()
        return ComponentHealth(
            component_id="trading_cache",
            state=ComponentState.RUNNING,
            metrics={
                "orders": len(snapshot["orders"]),
                "positions": len(snapshot["positions"]),
                "quotes": len(snapshot["quotes"]),
            },
        )


class ClockHealthCheck:
    """Placeholder for future NTP drift checks — today just confirms now() works."""

    def __init__(self, clock: Clock, max_drift_seconds: float | None = None) -> None:
        self._clock = clock
        self._max_drift_seconds = max_drift_seconds  # ponytail: unused until drift detection exists

    def check(self) -> ComponentHealth:
        try:
            self._clock.now()
        except Exception as exc:  # noqa: BLE001 — any clock failure flips the health state to ERROR
            return ComponentHealth(component_id="clock", state=ComponentState.ERROR, last_error=str(exc))
        return ComponentHealth(component_id="clock", state=ComponentState.RUNNING)


class AggregateHealthCheck:
    """Runs a list of HealthChecks; overall state is the worst of the individual results."""

    def __init__(self, checks: list[HealthCheck]) -> None:
        self._checks = checks

    def check(self) -> ComponentHealth:
        results = [c.check() for c in self._checks]
        by_id = {r.component_id: r for r in results}
        worst = max(results, key=lambda r: _SEVERITY[r.state], default=None)
        state = worst.state if worst is not None else ComponentState.RUNNING
        return ComponentHealth(component_id="aggregate", state=state, metrics={"components": by_id})
