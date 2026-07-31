"""In-memory metrics collector (tests for global metrics instance)."""

from infrastructure.observability.metrics import metrics


def test_increment_and_gauge() -> None:
    metrics.orders_submitted.inc(mode="test")
    metrics.orders_submitted.inc(mode="test")
    metrics.position_quantity.set(5, instrument="RELIANCE")
    # Just verify it doesn't error
