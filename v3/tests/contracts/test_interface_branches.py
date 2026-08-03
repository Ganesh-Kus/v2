"""Interface branch contract tests (F21, D-26).

Closes the coverage gaps in ``interface/cli.py`` (was 53%) and
``interface/api.py`` (was 66%): CLI no-command help, health-with-runtime,
quote success/KeyError/generic-exception, order success/failure, scanner
subcommand; and the HTTP /health/ready RUNNING(200) vs ERROR(503) branches.
"""

from __future__ import annotations

import json
from decimal import Decimal

from tradex_v3.config.schema import AppConfig
from tradex_v3.domain import Equity, Price
from tradex_v3.interface.api import HealthApp
from tradex_v3.interface.cli import run_cli
from tradex_v3.runtime.health import ComponentHealth, ComponentState
from tradex_v3.runtime.startup import boot


def _config() -> AppConfig:
    return AppConfig(environment="PAPER")


def _reliance() -> Equity:
    return Equity.of("NSE", "RELIANCE")


# ---------------------------------------------------------------------------
# CLI — help + runtime-bound branches
# ---------------------------------------------------------------------------


def test_cli_no_command_prints_help_and_returns_2(capsys) -> None:
    code = run_cli([])
    assert code == 2
    captured = capsys.readouterr()
    assert "usage" in captured.err


def test_cli_health_with_runtime(capsys) -> None:
    runtime = boot(_config())
    code = run_cli(["health"], runtime=runtime)
    assert code == 0
    captured = capsys.readouterr()
    assert "session=" in captured.out
    assert "PAPER" in captured.out


def test_cli_quote_success_with_seeded_tape(capsys) -> None:
    runtime = boot(_config())
    runtime.broker.set_quote(_reliance(), ltp=Price(value=Decimal("2500")))
    code = run_cli(["quote", "RELIANCE"], runtime=runtime)
    assert code == 0
    assert "ltp=2500" in capsys.readouterr().out


def test_cli_quote_missing_symbol_is_loud(capsys) -> None:
    runtime = boot(_config())
    code = run_cli(["quote", "NOPE"], runtime=runtime)
    assert code == 0  # KeyError -> friendly message
    assert "no quote for NOPE" in capsys.readouterr().out


def test_cli_quote_generic_failure_returns_1(capsys) -> None:
    class _BrokenMarket:
        def quote(self, instrument: object) -> object:
            raise RuntimeError("market down")

    class _BrokenSession:
        def equity(self, exchange: str, symbol: str) -> Equity:
            return _reliance()

        def market(self) -> _BrokenMarket:
            return _BrokenMarket()

    class _Runtime:
        session = _BrokenSession()
        config = _config()

    code = run_cli(["quote", "RELIANCE"], runtime=_Runtime())
    assert code == 1
    assert "quote failed: market down" in capsys.readouterr().out


def test_cli_order_success_with_runtime(capsys) -> None:
    runtime = boot(_config())
    code = run_cli(["order", "--symbol", "RELIANCE", "--price", "100"], runtime=runtime)
    assert code == 0
    captured = capsys.readouterr()
    assert "order " in captured.out
    assert "status=" in captured.out


def test_cli_order_failure_returns_1(capsys) -> None:
    class _BrokenTrade:
        def place_order(self, request: object) -> object:
            raise RuntimeError("rejected by broker")

    class _BrokenSession:
        def equity(self, exchange: str, symbol: str) -> Equity:
            return _reliance()

        def trade(self) -> _BrokenTrade:
            return _BrokenTrade()

    class _Runtime:
        session = _BrokenSession()
        config = _config()

    code = run_cli(["order", "--symbol", "RELIANCE", "--price", "100"], runtime=_Runtime())
    assert code == 1
    assert "order failed: rejected by broker" in capsys.readouterr().out


def test_cli_scanner_subcommand(capsys) -> None:
    runtime = boot(_config())
    code = run_cli(["scanner"], runtime=runtime)
    assert code == 0
    assert capsys.readouterr().out == ""  # empty universe -> no results


# ---------------------------------------------------------------------------
# HTTP API — /health/ready RUNNING vs ERROR
# ---------------------------------------------------------------------------


class _RunningAggregate:
    def check(self) -> ComponentHealth:
        return ComponentHealth(component_id="aggregate", state=ComponentState.RUNNING, details={})


class _ErrorAggregate:
    def check(self) -> ComponentHealth:
        return ComponentHealth(
            component_id="aggregate", state=ComponentState.ERROR, details={"bus": "down"}
        )


def test_health_ready_running_returns_200() -> None:
    app = HealthApp(aggregate=_RunningAggregate())
    status, body = app.request("GET", "/health/ready")
    assert status == 200
    assert json.loads(body)["status"] == "ok"


def test_health_ready_error_returns_503() -> None:
    app = HealthApp(aggregate=_ErrorAggregate())
    status, body = app.request("GET", "/health/ready")
    assert status == 503
    assert json.loads(body)["status"] == "ERROR"


def test_health_live_returns_200() -> None:
    app = HealthApp(aggregate=_RunningAggregate())
    status, body = app.request("GET", "/health/live")
    assert status == 200
    assert json.loads(body)["check"] == "live"


def test_health_unknown_path_returns_404() -> None:
    app = HealthApp(aggregate=_RunningAggregate())
    status, body = app.request("GET", "/nope")
    assert status == 404
    assert json.loads(body)["check"] == "path"


def test_health_non_get_returns_405() -> None:
    app = HealthApp(aggregate=_RunningAggregate())
    status, body = app.request("POST", "/health/live")
    assert status == 405
    assert json.loads(body)["check"] == "method"


def test_health_default_aggregate_constructs() -> None:
    # Real AggregateHealthCheck + ClockHealthCheck wiring (no injected aggregate)
    app = HealthApp()
    status, _ = app.request("GET", "/health/live")
    assert status == 200


def test_health_default_aggregate_ready_runs_clock_check() -> None:
    # ClockHealthCheck with a live clock deterministically returns RUNNING
    app = HealthApp()
    status, body = app.request("GET", "/health/ready")
    assert status == 200
    assert json.loads(body)["status"] == "ok"


def test_health_shutdown_before_serve_is_safe() -> None:
    app = HealthApp(aggregate=_RunningAggregate())
    app.shutdown()
    app.shutdown()
    status, _ = app.request("GET", "/health/live")
    assert status == 200


def test_health_serve_forever_round_trip() -> None:
    """Real loopback HTTP round-trip through serve_forever's handler."""
    import http.client
    import socket
    import threading
    import time

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()

    app = HealthApp(aggregate=_RunningAggregate())
    thread = threading.Thread(target=app.serve_forever, args=("127.0.0.1", port), daemon=True)
    thread.start()
    try:
        conn = None
        for _ in range(50):
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                conn.request("GET", "/health/live")
                break
            except OSError:
                conn = None
                time.sleep(0.02)
        assert conn is not None, "health server did not come up"
        resp = conn.getresponse()
        assert resp.status == 200
        assert json.loads(resp.read())["check"] == "live"
        conn.close()
    finally:
        app.shutdown()
        thread.join(timeout=1)
    assert not thread.is_alive()
