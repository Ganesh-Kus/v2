"""Follow-up contracts for runtime metrics, config loading, and strategy routing.

These tests close the residual branches identified in ``docs/coverage-report.md``
without changing public behavior or importing anything outside v3.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tradex_v3.config.loader import load_config
from tradex_v3.runtime.metrics import MetricsRegistry
from tradex_v3.strategy.engine import StrategyEngine

# ---------------------------------------------------------------------------
# MetricsRegistry — wrapper methods, labels, and bucket reuse (N11)
# ---------------------------------------------------------------------------


def test_metrics_registry_supports_gauge_histogram_and_labels() -> None:
    registry = MetricsRegistry()

    gauge = registry.gauge("open_positions", "open positions")
    gauge.set(3, account="paper")
    assert registry.gauge("open_positions") is gauge
    assert registry.get("open_positions") == 3

    histogram = registry.histogram("order_latency", "order latency")
    histogram.observe(0.25, venue="paper")
    histogram.observe(0.75, venue="paper")
    assert registry.histogram("order_latency") is histogram
    assert registry.get("order_latency") == pytest.approx(1.0)

    counter = registry.counter("orders", "orders")
    counter.inc(2, venue="paper")
    assert registry.counter("orders") is counter
    assert registry.snapshot() == {
        "orders": 2,
        "open_positions": 3,
        "order_latency": pytest.approx(1.0),
    }


# ---------------------------------------------------------------------------
# Config loader — file, JSON, and schema failure paths (F22)
# ---------------------------------------------------------------------------


def test_load_config_missing_file_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "missing.json")


def test_load_config_invalid_json_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "invalid.json"
    path.write_text("{not-json")
    with pytest.raises(ValueError, match="invalid JSON"):
        load_config(path)


def test_load_config_requires_object_root(tmp_path: Path) -> None:
    path = tmp_path / "list.json"
    path.write_text(json.dumps(["PAPER"]))
    with pytest.raises(ValueError, match="root must be an object"):
        load_config(path)


def test_load_config_rejects_non_object_nested_section(tmp_path: Path) -> None:
    path = tmp_path / "nested.json"
    path.write_text(json.dumps({"broker": "paper"}))
    with pytest.raises(ValueError, match="config must be an object"):
        load_config(path)


# ---------------------------------------------------------------------------
# StrategyEngine — fill/event routing, stop, and no-op branches (F11)
# ---------------------------------------------------------------------------


class _RecordingStrategy:
    strategy_id = "followup"

    def __init__(self) -> None:
        self.fills: list[object] = []
        self.events: list[object] = []
        self.started = 0
        self.stopped = 0

    def on_start(self, event: object = None) -> None:
        self.started += 1

    def on_stop(self, event: object = None) -> None:
        self.stopped += 1

    def on_bar(self, candle: object, features: dict[str, float] | None = None) -> None:
        pass

    def on_quote(self, quote: object) -> None:
        pass

    def on_fill(self, fill: object) -> None:
        self.fills.append(fill)

    def on_event(self, event: object) -> None:
        self.events.append(event)


def test_strategy_engine_routes_fill_event_and_stop() -> None:
    strategy = _RecordingStrategy()
    engine = StrategyEngine()
    engine.register(strategy)

    fill = object()
    event = object()
    engine.on_fill(fill)
    engine.on_event(event)
    engine.start_strategy(strategy.strategy_id)
    engine.stop_strategy(strategy.strategy_id)

    assert strategy.fills == [fill]
    assert strategy.events == [event]
    assert strategy.started == 1
    assert strategy.stopped == 1


def test_strategy_engine_ignores_missing_strategy_and_order_callback() -> None:
    engine = StrategyEngine()
    engine.start_strategy("missing")
    engine.stop_strategy("missing")
    engine.emit_order(object())
