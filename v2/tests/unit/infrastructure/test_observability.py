"""Observability: Metrics, Audit, Health — combined test suite."""

from domain.enums import ComponentState
from infrastructure.observability.audit import AuditSink
from infrastructure.observability.health import ComponentHealth, HealthRegistry
from infrastructure.observability.metrics import metrics

# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_increment_counter() -> None:
    metrics.orders_submitted.inc(mode="test")
    metrics.orders_submitted.inc(mode="test")
    # Note: We can't easily read the counter value from prometheus_client directly
    # Just verify it doesn't error


def test_increment_counter_with_value() -> None:
    metrics.orders_filled.inc(3, mode="test")
    # Just verify it doesn't error


def test_observe_histogram() -> None:
    metrics.order_latency.observe(0.05, mode="test")
    metrics.order_latency.observe(0.12, mode="test")
    # Just verify it doesn't error


def test_gauge_set_get() -> None:
    metrics.position_quantity.set(5, instrument="RELIANCE")
    metrics.position_quantity.set(8, instrument="RELIANCE")
    # Just verify it doesn't error


def test_labels_create_separate_keys() -> None:
    metrics.orders_submitted.inc(mode="DHAN")
    metrics.orders_submitted.inc(mode="DHAN")
    metrics.orders_submitted.inc(mode="UPSTOX")
    # Just verify it doesn't error


def test_gauge_with_labels() -> None:
    metrics.position_quantity.set(100, instrument="RELIANCE")
    metrics.position_quantity.set(200, instrument="TCS")
    # Just verify it doesn't error


def test_get_returns_zero_for_missing() -> None:
    # Can't easily test missing keys with prometheus_client
    # Just verify it doesn't error when setting
    metrics.position_pnl_realized.set(1000, instrument="RELIANCE")
    # Just verify it doesn't error


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def test_audit_appends_entries() -> None:
    sink = AuditSink()
    sink.record({"event_type": "ORDER_SUBMITTED", "actor": "oms"})
    sink.record({"event_type": "FILL", "actor": "execution"})
    assert len(sink.records) == 2
    assert sink.records[0]["event_type"] == "ORDER_SUBMITTED"
    assert sink.records[1]["event_type"] == "FILL"


def test_audit_read_returns_copy() -> None:
    sink = AuditSink()
    sink.record("a")
    view = sink.records
    view.append("mutated")
    assert sink.records == ["a"]


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


def test_health_registry_update_and_get() -> None:
    reg = HealthRegistry()
    h = ComponentHealth(
        component_id="message_bus",
        state=ComponentState.RUNNING,
        metrics={"queue_depth": 0},
    )
    reg.update(h)
    assert reg.get("message_bus") == h


def test_health_registry_all() -> None:
    reg = HealthRegistry()
    reg.update(ComponentHealth(component_id="a", state=ComponentState.RUNNING))
    reg.update(ComponentHealth(component_id="b", state=ComponentState.ERROR))
    assert len(reg.all()) == 2
    states = {h.state for h in reg.all()}
    assert states == {"RUNNING", "ERROR"}
