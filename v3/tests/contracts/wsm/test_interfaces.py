"""WS-M contract tests: CLI (F21), HTTP health API (F21), TUI diagnostics (F27)."""

from __future__ import annotations

import json

from tradex_v3.config.schema import AppConfig, BrokerConfig, LoggingConfig, RiskConfig
from tradex_v3.interface.api import HealthApp
from tradex_v3.interface.cli import run_cli
from tradex_v3.interface.tui import diagnose, render_status
from tradex_v3.runtime.startup import boot


def _config() -> AppConfig:
    return AppConfig(
        environment="PAPER",
        broker=BrokerConfig(name="paper", environment="PAPER"),
        risk=RiskConfig(kill_switch_default=False),
        logging=LoggingConfig(level="INFO"),
    )


# ---------------------------------------------------------------------------
# F21 — CLI
# ---------------------------------------------------------------------------


def test_cli_health_subcommand() -> None:
    code = run_cli(["health"])
    assert code == 0


def test_cli_quote_requires_runtime() -> None:
    code = run_cli(["quote", "RELIANCE"])
    assert code != 0  # no runtime bound -> loud failure, not silent


def test_cli_unknown_command() -> None:
    code = run_cli(["bogus"])
    assert code == 2  # argparse error


def test_cli_with_runtime_quote() -> None:
    runtime = boot(_config())
    code = run_cli(["quote", "RELIANCE"], runtime=runtime)
    assert code == 0


# ---------------------------------------------------------------------------
# F21 — HTTP health API (stdlib server, no FastAPI)
# ---------------------------------------------------------------------------


def test_health_app_live() -> None:
    app = HealthApp()
    status, body = app.request("GET", "/health/live")
    assert status == 200
    assert json.loads(body)["status"] == "ok"


def test_health_app_ready() -> None:
    app = HealthApp()
    status, _ = app.request("GET", "/health/ready")
    assert status in (200, 503)


def test_health_app_method_not_allowed() -> None:
    app = HealthApp()
    status, _ = app.request("POST", "/health/live")
    assert status == 405


def test_health_app_unknown_path() -> None:
    app = HealthApp()
    status, _ = app.request("GET", "/nope")
    assert status == 404


# ---------------------------------------------------------------------------
# F27 — TUI diagnostics
# ---------------------------------------------------------------------------


def test_diagnose_reports_connectivity() -> None:
    runtime = boot(_config())
    report = diagnose(runtime)
    assert "broker_connected" in report
    assert "session_state" in report
    assert isinstance(report["orders"], int)
    assert isinstance(report["positions"], int)


def test_render_status_is_string() -> None:
    runtime = boot(_config())
    text = render_status(runtime)
    assert isinstance(text, str)
    assert "PAPER" in text
