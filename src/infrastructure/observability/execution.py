"""Infrastructure adapters for application execution observability."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Any

from application.execution.observability import ExecutionMetrics, ExecutionTracing
from infrastructure.observability.metrics import metrics
from infrastructure.observability.tracing import trace_fill_source_submit, trace_risk_check


class PrometheusExecutionMetrics(ExecutionMetrics):
    """Map execution telemetry to the shared Prometheus registry."""

    _MODE = "unknown"

    def orders_rejected(self, *, reason: str) -> None:
        metrics.orders_rejected.inc(mode=self._MODE, reason=reason)

    def fill_source_latency(self, seconds: float) -> None:
        metrics.fill_source_latency.observe(seconds, mode=self._MODE)

    def orders_submitted(self) -> None:
        metrics.orders_submitted.inc(mode=self._MODE)

    def orders_filled(self) -> None:
        metrics.orders_filled.inc(mode=self._MODE)

    def order_latency(self, seconds: float) -> None:
        metrics.order_latency.observe(seconds, mode=self._MODE)

    def kill_switch_active(self) -> None:
        metrics.kill_switch_active.set(1)

    def reconciliation_drift(self, *, kind: str, severity: str) -> None:
        metrics.reconciliation_drifts.inc(kind=kind, severity=severity)

    def reconciliation_duration(self, seconds: float) -> None:
        metrics.reconciliation_duration.observe(seconds)


class OpenTelemetryExecutionTracing(ExecutionTracing):
    """Map execution spans to the shared OpenTelemetry helpers."""

    def risk_check(self) -> AbstractContextManager[Any]:
        return trace_risk_check()

    def fill_source_submit(self, *, mode: str) -> AbstractContextManager[Any]:
        return trace_fill_source_submit(mode=mode)


execution_metrics = PrometheusExecutionMetrics()
execution_tracing = OpenTelemetryExecutionTracing()
