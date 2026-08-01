"""Health checks — component health protocol, aggregate worst-state (N11, D-25)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

_SEVERITY = {
    "ERROR": 3,
    "DEGRADED": 2,
    "RUNNING": 1,
    "UNKNOWN": 0,
}


class ComponentState(StrEnum):
    RUNNING = "RUNNING"
    DEGRADED = "DEGRADED"
    ERROR = "ERROR"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ComponentHealth:
    component_id: str
    state: ComponentState = ComponentState.RUNNING
    details: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class HealthCheck(Protocol):
    def check(self) -> ComponentHealth: ...


class MessageBusHealthCheck:
    def __init__(self, bus: Any) -> None:
        self._bus = bus

    def check(self) -> ComponentHealth:
        stopped = bool(getattr(self._bus, "stopped", False))
        return ComponentHealth(
            component_id="message_bus",
            state=ComponentState.ERROR if stopped else ComponentState.RUNNING,
            details={"stopped": stopped},
        )


class CacheHealthCheck:
    def __init__(self, cache: Any) -> None:
        self._cache = cache

    def check(self) -> ComponentHealth:
        snapshot = self._cache.snapshot() if hasattr(self._cache, "snapshot") else {}
        return ComponentHealth(
            component_id="trading_cache",
            state=ComponentState.RUNNING,
            details={
                "orders": len(snapshot.get("orders", {})),
                "positions": len(snapshot.get("positions", {})),
            },
        )


class ClockHealthCheck:
    def __init__(self, clock: Any) -> None:
        self._clock = clock

    def check(self) -> ComponentHealth:
        try:
            self._clock.now()
        except Exception as exc:  # noqa: BLE001 — any clock failure flips to ERROR
            return ComponentHealth(
                component_id="clock",
                state=ComponentState.ERROR,
                details={"error": str(exc)},
            )
        return ComponentHealth(component_id="clock", state=ComponentState.RUNNING, details={})


class AggregateHealthCheck:
    """Overall state is the worst of the individual results."""

    def __init__(self, checks: list[HealthCheck]) -> None:
        self._checks = checks

    def check(self) -> ComponentHealth:
        results = [c.check() for c in self._checks]
        worst = max(results, key=lambda r: _SEVERITY[r.state.value], default=None)
        if worst is None:
            return ComponentHealth(
                component_id="aggregate", state=ComponentState.RUNNING, details={}
            )
        return ComponentHealth(
            component_id="aggregate",
            state=worst.state,
            details={r.component_id: r.state.value for r in results},
        )

    def is_ready(self) -> bool:
        return self.check().state is ComponentState.RUNNING


__all__ = [
    "AggregateHealthCheck",
    "CacheHealthCheck",
    "ClockHealthCheck",
    "ComponentHealth",
    "ComponentState",
    "HealthCheck",
    "MessageBusHealthCheck",
]
