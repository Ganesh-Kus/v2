"""Prometheus metrics for trading system observability."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

try:
    from prometheus_client import Counter, Gauge, Histogram, Summary
    PROMETHEUS_AVAILABLE = True
except ImportError:
    PROMETHEUS_AVAILABLE = False
    Counter = Gauge = Histogram = Summary = object


@dataclass
class MetricsRegistry:
    """Centralized metrics registry for the trading system."""

    # Order metrics
    orders_submitted: Counter = field(default_factory=lambda: _counter(
        "orders_submitted_total", "Total orders submitted", ["mode"]
    ))
    orders_filled: Counter = field(default_factory=lambda: _counter(
        "orders_filled_total", "Total orders filled", ["mode"]
    ))
    orders_rejected: Counter = field(default_factory=lambda: _counter(
        "orders_rejected_total", "Total orders rejected by risk", ["mode", "reason"]
    ))
    orders_cancelled: Counter = field(default_factory=lambda: _counter(
        "orders_cancelled_total", "Total orders cancelled", ["mode"]
    ))

    # Latency metrics
    order_latency: Histogram = field(default_factory=lambda: _histogram(
        "order_latency_seconds", "Order submission latency", ["mode"]
    ))
    risk_check_latency: Histogram = field(default_factory=lambda: _histogram(
        "risk_check_latency_seconds", "Risk check latency"
    ))
    fill_source_latency: Histogram = field(default_factory=lambda: _histogram(
        "fill_source_latency_seconds", "Fill source latency", ["mode"]
    ))

    # Position/PnL metrics
    position_quantity: Gauge = field(default_factory=lambda: _gauge(
        "position_quantity", "Current position quantity", ["instrument"]
    ))
    position_pnl_realized: Gauge = field(default_factory=lambda: _gauge(
        "position_pnl_realized", "Realized PnL", ["instrument"]
    ))
    position_pnl_unrealized: Gauge = field(default_factory=lambda: _gauge(
        "position_pnl_unrealized", "Unrealized PnL", ["instrument"]
    ))

    # Reconciliation metrics
    reconciliation_drifts: Counter = field(default_factory=lambda: _counter(
        "reconciliation_drifts_total", "Reconciliation drift count", ["kind", "severity"]
    ))
    reconciliation_duration: Histogram = field(default_factory=lambda: _histogram(
        "reconciliation_duration_seconds", "Reconciliation duration"
    ))

    # System metrics
    message_bus_queue_depth: Gauge = field(default_factory=lambda: _gauge(
        "message_bus_queue_depth", "Message bus queue depth"
    ))
    message_bus_latency: Histogram = field(default_factory=lambda: _histogram(
        "message_bus_latency_seconds", "Message bus publish latency"
    ))
    kill_switch_active: Gauge = field(default_factory=lambda: _gauge(
        "kill_switch_active", "Kill switch active (1=active, 0=inactive)"
    ))


class _NoOpMetric:
    """No-op metric when prometheus_client not available."""

    def inc(self, amount: float = 1, **labels) -> None:
        pass

    def dec(self, amount: float = 1, **labels) -> None:
        pass

    def set(self, value: float, **labels) -> None:
        pass

    def observe(self, amount: float, **labels) -> None:
        pass

    def labels(self, **kwargs) -> "_NoOpMetric":
        return self

    def __call__(self, *args, **kwargs) -> "_NoOpMetric":
        return self


# Wrapper to provide consistent API over prometheus_client
class _MetricWrapper:
    """Wrapper to provide consistent API for Counter, Gauge, Histogram."""

    def __init__(self, metric) -> None:
        self._metric = metric

    def inc(self, amount: float = 1, **labels) -> None:
        if labels:
            self._metric.labels(**labels).inc(amount)
        else:
            self._metric.inc(amount)

    def dec(self, amount: float = 1, **labels) -> None:
        if labels:
            self._metric.labels(**labels).dec(amount)
        else:
            self._metric.dec(amount)

    def set(self, value: float, **labels) -> None:
        if labels:
            self._metric.labels(**labels).set(value)
        else:
            self._metric.set(value)

    def observe(self, amount: float, **labels) -> None:
        if labels:
            self._metric.labels(**labels).observe(amount)
        else:
            self._metric.observe(amount)

    def labels(self, **kwargs):
        return self._metric.labels(**kwargs)


def _counter(name: str, documentation: str, labelnames: list[str] = None) -> Counter:
    if not PROMETHEUS_AVAILABLE:
        return _NoOpMetric()
    return _MetricWrapper(Counter(name, documentation, labelnames or []))


def _gauge(name: str, documentation: str, labelnames: list[str] = None) -> Gauge:
    if not PROMETHEUS_AVAILABLE:
        return _NoOpMetric()
    return _MetricWrapper(Gauge(name, documentation, labelnames or []))


def _histogram(name: str, documentation: str, labelnames: list[str] = None) -> Histogram:
    if not PROMETHEUS_AVAILABLE:
        return _NoOpMetric()
    return _MetricWrapper(Histogram(name, documentation, labelnames or []))


# Global registry instance
metrics = MetricsRegistry()

# Backward compatibility alias
Metrics = MetricsRegistry