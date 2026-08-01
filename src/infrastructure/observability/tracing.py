"""OpenTelemetry distributed tracing for the trading system.

Mirrors the metrics.py pattern: try to use the real SDK, fall back to a
no-op tracer with the same call surface when opentelemetry isn't installed.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Self

try:
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False
    trace = None  # type: ignore[assignment]


class _NoOpSpan:
    """No-op span when opentelemetry not available."""

    def set_attribute(self, key: str, value: Any) -> None:
        pass

    def record_exception(self, exc: BaseException) -> None:
        pass

    def set_status(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


class _NoOpTracer:
    """No-op tracer with the same call surface as an OTel tracer."""

    @contextmanager
    def start_as_current_span(
        self, name: str, attributes: dict[str, Any] | None = None, **kwargs: Any
    ) -> Iterator[_NoOpSpan]:
        yield _NoOpSpan()


def _get_tracer() -> Any:
    if not OTEL_AVAILABLE:
        return _NoOpTracer()
    return trace.get_tracer(__name__)


def init_tracing(service_name: str, otlp_endpoint: str | None = None) -> Any:
    """Configure the global TracerProvider and (re)bind the module `tracer`.

    Falls back to a no-op tracer if opentelemetry isn't installed. Returns
    the resulting tracer either way.
    """
    global tracer
    if not OTEL_AVAILABLE:
        tracer = _NoOpTracer()
        return tracer

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if otlp_endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )

            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint)))
        except ImportError:
            pass  # exporter package not installed; provider still records spans locally
    trace.set_tracer_provider(provider)
    tracer = trace.get_tracer(__name__)
    return tracer


# Module-level tracer, usable immediately as `with tracer.start_as_current_span(...)`
# without calling init_tracing() first (matches OTel's default-provider behavior).
tracer = _get_tracer()


@contextmanager
def trace_execution_engine_submit(correlation_id: Any) -> Iterator[Any]:
    with tracer.start_as_current_span(
        "execution_engine.submit", attributes={"correlation_id": str(correlation_id)}
    ) as span:
        yield span


@contextmanager
def trace_risk_check() -> Iterator[Any]:
    with tracer.start_as_current_span("risk.check_order") as span:
        yield span


@contextmanager
def trace_fill_source_submit(mode: str) -> Iterator[Any]:
    with tracer.start_as_current_span("fill_source.submit", attributes={"mode": mode}) as span:
        yield span


@contextmanager
def trace_reconciliation() -> Iterator[Any]:
    with tracer.start_as_current_span("execution_engine.reconcile") as span:
        yield span
