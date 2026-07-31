"""Tracing smoke tests: real OTel path and no-op fallback path."""

import infrastructure.observability.tracing as tracing_mod
from infrastructure.observability.tracing import (
    init_tracing,
    trace_execution_engine_submit,
    trace_fill_source_submit,
    trace_reconciliation,
    trace_risk_check,
)


def test_module_tracer_usable_without_init() -> None:
    # `tracer` is bound at import time; must work before init_tracing() is called.
    with tracing_mod.tracer.start_as_current_span("smoke", attributes={"k": "v"}):
        pass


def test_init_tracing_returns_working_tracer() -> None:
    tracer = init_tracing("trading-system-test")
    with tracer.start_as_current_span("smoke-init"):
        pass


def test_init_tracing_with_bad_otlp_endpoint_does_not_raise() -> None:
    # No collector listening; span export happens async/on flush, setup itself must not raise.
    tracer = init_tracing("trading-system-test", otlp_endpoint="localhost:0")
    with tracer.start_as_current_span("smoke-otlp"):
        pass


def test_helper_spans_do_not_raise() -> None:
    with trace_execution_engine_submit("corr-123"):
        pass
    with trace_risk_check():
        pass
    with trace_fill_source_submit(mode="paper"):
        pass
    with trace_reconciliation():
        pass


def test_nested_spans_do_not_raise() -> None:
    with trace_execution_engine_submit("corr-456"):
        with trace_risk_check():
            pass
        with trace_fill_source_submit(mode="live"):
            pass


def test_exception_inside_span_propagates() -> None:
    try:
        with trace_risk_check():
            raise ValueError("boom")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError to propagate through span context manager")


def test_noop_fallback_path(monkeypatch) -> None:
    """Force the no-op path (as if opentelemetry weren't installed) and verify
    it behaves identically: init_tracing, module tracer, and helpers all work.
    """
    monkeypatch.setattr(tracing_mod, "OTEL_AVAILABLE", False)
    monkeypatch.setattr(tracing_mod, "tracer", tracing_mod._NoOpTracer())

    tracer = init_tracing("trading-system-test-noop")
    assert isinstance(tracer, tracing_mod._NoOpTracer)
    assert isinstance(tracing_mod.tracer, tracing_mod._NoOpTracer)

    with tracer.start_as_current_span("noop-smoke", attributes={"a": 1}) as span:
        span.set_attribute("b", 2)
        span.set_status("ok")

    with trace_execution_engine_submit("corr-noop"):
        with trace_risk_check():
            pass
        with trace_fill_source_submit(mode="paper"):
            pass
    with trace_reconciliation():
        pass
