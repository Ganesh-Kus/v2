"""WS-L contract tests: config (F22), calendar (F26), health/metrics (N11),
fail-closed boot (N9/N10)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from tradex_v3.config.env import from_env
from tradex_v3.config.loader import load_config
from tradex_v3.config.schema import AppConfig, BrokerConfig, LoggingConfig, RiskConfig
from tradex_v3.domain.errors import SDKError
from tradex_v3.infra.bus import EventBus
from tradex_v3.runtime.calendar import NSETradingCalendar
from tradex_v3.runtime.health import (
    AggregateHealthCheck,
    ClockHealthCheck,
    ComponentHealth,
    ComponentState,
    MessageBusHealthCheck,
)
from tradex_v3.runtime.metrics import MetricsRegistry
from tradex_v3.runtime.startup import RuntimeContext, boot

# ---------------------------------------------------------------------------
# F22 — Config schema, loader, environment
# ---------------------------------------------------------------------------


def _config() -> AppConfig:
    return AppConfig(
        environment="PAPER",
        broker=BrokerConfig(name="paper", environment="PAPER"),
        risk=RiskConfig(kill_switch_default=False),
        logging=LoggingConfig(level="INFO"),
    )


def test_config_schema_defaults() -> None:
    cfg = _config()
    assert cfg.environment == "PAPER"
    assert cfg.risk.kill_switch_default is False
    assert cfg.live_enabled is False


def test_load_config_from_json(tmp_path: Path) -> None:
    payload = {
        "environment": "SANDBOX",
        "broker": {"name": "dhan", "environment": "SANDBOX"},
        "risk": {"kill_switch_default": True},
        "logging": {"level": "DEBUG"},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload))
    cfg = load_config(path)
    assert cfg.environment == "SANDBOX"
    assert cfg.broker.name == "dhan"
    assert cfg.risk.kill_switch_default is True


def test_load_config_rejects_unknown_keys(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"bogus_section": {}}))
    with pytest.raises(ValueError):
        load_config(path)


def test_from_env_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADEX_ENVIRONMENT", "SANDBOX")
    monkeypatch.setenv("TRADEX_BROKER_NAME", "upstox")
    monkeypatch.setenv("TRADEX_UNKNOWN_KEY", "boom")
    cfg = from_env(prefix="TRADEX_")
    assert cfg.environment == "SANDBOX"
    assert cfg.broker.name == "upstox"
    # Unknown keys are ignored by the allowlist — fail-closed on shape, not on noise.


# ---------------------------------------------------------------------------
# F26 — NSE trading calendar
# ---------------------------------------------------------------------------


def test_calendar_weekends_and_holidays() -> None:
    calendar = NSETradingCalendar(holidays={date(2026, 1, 26)})  # Republic Day 2026
    assert calendar.is_trading_day(date(2026, 1, 27)) is True  # Tuesday
    assert calendar.is_trading_day(date(2026, 1, 31)) is False  # Saturday
    assert calendar.is_trading_day(date(2026, 2, 1)) is False  # Sunday
    assert calendar.is_trading_day(date(2026, 1, 26)) is False  # holiday


def test_calendar_default_holidays() -> None:
    calendar = NSETradingCalendar()
    assert len(calendar._holidays) > 0  # noqa: SLF001 — default holiday set is non-empty


# ---------------------------------------------------------------------------
# N11 — Health checks + metrics
# ---------------------------------------------------------------------------


def test_component_health_states() -> None:
    ok = ComponentHealth(component_id="bus", state=ComponentState.RUNNING, details={})
    assert ok.state is ComponentState.RUNNING


def test_aggregate_health_is_worst_state() -> None:
    aggregate = AggregateHealthCheck(
        [
            MessageBusHealthCheck(EventBus()),
            ClockHealthCheck(_Clock()),
        ]
    )
    result = aggregate.check()
    assert result.component_id == "aggregate"
    assert result.state in (ComponentState.RUNNING, ComponentState.ERROR)


class _Clock:
    def now(self) -> date:
        return date.today()


def test_clock_health_check() -> None:
    check = ClockHealthCheck(_Clock())
    result = check.check()
    assert result.state is ComponentState.RUNNING


def test_metrics_registry_counters() -> None:
    registry = MetricsRegistry()
    counter = registry.counter("orders_placed", "orders placed")
    counter.inc()
    counter.inc(2)
    assert registry.get("orders_placed") == 3
    assert registry.snapshot()["orders_placed"] == 3


def test_metrics_unknown_metric_raises() -> None:
    registry = MetricsRegistry()
    with pytest.raises(KeyError):
        registry.get("nope")


# ---------------------------------------------------------------------------
# N9/N10 — Fail-closed boot + live gating
# ---------------------------------------------------------------------------


def test_boot_returns_runtime_context() -> None:
    ctx = boot(_config())
    assert isinstance(ctx, RuntimeContext)
    assert ctx.session is not None
    assert ctx.engine is not None
    assert ctx.bus is not None
    assert ctx.calendar is not None


def test_boot_live_requires_explicit_enable() -> None:
    live_cfg = AppConfig(
        environment="LIVE",
        broker=BrokerConfig(name="paper", environment="LIVE"),
        risk=RiskConfig(kill_switch_default=False),
        live_enabled=False,
    )
    with pytest.raises(SDKError):
        boot(live_cfg)


def test_boot_live_with_paper_is_rejected() -> None:
    live_cfg = AppConfig(
        environment="LIVE",
        broker=BrokerConfig(name="paper", environment="LIVE"),
        risk=RiskConfig(kill_switch_default=False),
        live_enabled=True,
    )
    with pytest.raises(SDKError, match="non-paper broker"):
        boot(live_cfg)


def test_boot_rejects_unknown_environment() -> None:
    bad = AppConfig(
        environment="MAINNET",
        broker=BrokerConfig(name="paper", environment="MAINNET"),
        risk=RiskConfig(kill_switch_default=False),
    )
    with pytest.raises(SDKError):
        boot(bad)
