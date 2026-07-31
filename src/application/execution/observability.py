"""Application-owned observability ports for the execution spine.

The application layer records execution telemetry through these small ports.
Infrastructure supplies concrete adapters at the composition root; application
code remains independent of Prometheus/OpenTelemetry implementations.
"""

from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from typing import Any, Protocol


class ExecutionMetrics(Protocol):
    """Metrics operations required by :class:`ExecutionEngine`."""

    def orders_rejected(self, *, reason: str) -> None: ...

    def fill_source_latency(self, seconds: float) -> None: ...

    def orders_submitted(self) -> None: ...

    def orders_filled(self) -> None: ...

    def order_latency(self, seconds: float) -> None: ...

    def kill_switch_active(self) -> None: ...

    def reconciliation_drift(self, *, kind: str, severity: str) -> None: ...

    def reconciliation_duration(self, seconds: float) -> None: ...


class ExecutionTracing(Protocol):
    """Tracing context managers required by :class:`ExecutionEngine`."""

    def risk_check(self) -> AbstractContextManager[Any]: ...

    def fill_source_submit(self, *, mode: str) -> AbstractContextManager[Any]: ...


class NoOpExecutionMetrics:
    """Default metrics sink for isolated application/test execution."""

    def orders_rejected(self, *, reason: str) -> None:
        pass

    def fill_source_latency(self, seconds: float) -> None:
        pass

    def orders_submitted(self) -> None:
        pass

    def orders_filled(self) -> None:
        pass

    def order_latency(self, seconds: float) -> None:
        pass

    def kill_switch_active(self) -> None:
        pass

    def reconciliation_drift(self, *, kind: str, severity: str) -> None:
        pass

    def reconciliation_duration(self, seconds: float) -> None:
        pass


class NoOpExecutionTracing:
    """Default tracing sink for isolated application/test execution."""

    @staticmethod
    @contextmanager
    def _span() -> Any:
        yield None

    def risk_check(self) -> AbstractContextManager[Any]:
        return self._span()

    def fill_source_submit(self, *, mode: str) -> AbstractContextManager[Any]:
        return self._span()
