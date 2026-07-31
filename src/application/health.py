"""Application-facing health contracts and dependency checks.

The checks use structural inputs, so the application boundary does not depend on
infrastructure implementations. Runtime composition supplies message buses,
caches, and clocks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol, runtime_checkable

from domain.enums import ComponentState


@dataclass
class ComponentHealth:
    component_id: str
    state: ComponentState
    metrics: dict[str, Any] = field(default_factory=dict)
    last_error: str | None = None


@runtime_checkable
class HealthCheck(Protocol):
    def check(self) -> ComponentHealth: ...


class MessageBusHealthCheck:
    def __init__(self, bus: Any, warn_threshold: float = 0.8) -> None:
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
    def __init__(self, cache: Any) -> None:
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
    def __init__(self, clock: Any, max_drift_seconds: float | None = None) -> None:
        self._clock = clock
        self._max_drift_seconds = max_drift_seconds

    def check(self) -> ComponentHealth:
        try:
            self._clock.now()
        except (OSError, RuntimeError, ValueError) as exc:
            return ComponentHealth(
                component_id="clock",
                state=ComponentState.ERROR,
                last_error=str(exc),
            )
        return ComponentHealth(component_id="clock", state=ComponentState.RUNNING)


class AggregateHealthCheck:
    _SEVERITY: ClassVar[dict[ComponentState, int]] = {
        ComponentState.RUNNING: 0,
        ComponentState.INITIALIZED: 1,
        ComponentState.UNINITIALIZED: 2,
        ComponentState.STOPPED: 3,
        ComponentState.ERROR: 4,
    }

    def __init__(self, checks: list[HealthCheck]) -> None:
        self._checks = checks

    def check(self) -> ComponentHealth:
        results = [check.check() for check in self._checks]
        by_id = {result.component_id: result for result in results}
        worst = max(results, key=lambda result: self._SEVERITY[result.state], default=None)
        state = worst.state if worst is not None else ComponentState.RUNNING
        return ComponentHealth(component_id="aggregate", state=state, metrics={"components": by_id})
