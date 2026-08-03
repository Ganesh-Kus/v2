"""WS-G6 contract tests: ``check_connection`` CLI (F27/D-26 parity with v2's
``tradex.check_connection``).

The CLI is read-only (funds + positions via the Wave 3 ``verify_connection``
probe), prints a typed ``BLOCKED: TOTP cooldown — retry in Ns`` line instead of
a generic FAIL when a mint is cooldown-blocked, and returns 0 only when every
requested broker passes.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

import tradex_v3.interface.check_connection as check_connection_module
from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.domain.errors import AuthenticationError
from tradex_v3.infra.totp_cooldown import TotpRateLimitError

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _env_path(tmp_path: Path) -> str:
    return str(tmp_path / "missing.env")  # hermetic: never load a real .env.local


class _PassingBroker:
    """Minimal broker double whose verify/get_account/get_positions all succeed."""

    def connect(self) -> None: ...
    def close(self) -> None: ...

    def verify_connection(self) -> bool:
        return True

    def get_account(self) -> object:
        from decimal import Decimal

        from tradex_v3.domain.execution import AccountSnapshot
        from tradex_v3.domain.value_objects import AccountId, Money

        return AccountSnapshot(
            account_id=AccountId(value="dhan"),
            balance=Money(amount=Decimal("100"), currency="INR"),
            margin=Money(amount=Decimal("0"), currency="INR"),
            equity=Money(amount=Decimal("100"), currency="INR"),
        )

    def get_positions(self) -> list[object]:
        return []


class _BlockedBroker:
    """verify_connection raises the typed cooldown error (Wave 2/3)."""

    def connect(self) -> None: ...
    def close(self) -> None: ...

    def verify_connection(self) -> bool:
        raise TotpRateLimitError("dhan TOTP cooldown active; retry in 95s", remaining_seconds=95.0)

    def get_account(self) -> object:
        raise AssertionError("must not be called after BLOCKED")

    def get_positions(self) -> list[object]:
        raise AssertionError("must not be called after BLOCKED")


class _AuthFailBroker:
    def connect(self) -> None: ...
    def close(self) -> None: ...

    def verify_connection(self) -> bool:
        raise AuthenticationError("missing live credential: DHAN_CLIENT_ID")

    def get_account(self) -> object:
        raise AssertionError("must not be called after FAIL")

    def get_positions(self) -> list[object]:
        raise AssertionError("must not be called after FAIL")


def _dhan_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "static-secret")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.delenv("DHAN_PIN", raising=False)
    monkeypatch.delenv("DHAN_TOTP_SECRET", raising=False)
    monkeypatch.delenv("DHAN_TOKEN_PATH", raising=False)


# ---------------------------------------------------------------------------
# Arg parsing / exit codes
# ---------------------------------------------------------------------------


def test_cli_returns_2_for_unknown_broker() -> None:
    assert check_connection_module.main(["--broker", "bogus"]) == 2


def test_cli_help_returns_zero() -> None:
    assert check_connection_module.main(["--help"]) == 0


# ---------------------------------------------------------------------------
# PASS path
# ---------------------------------------------------------------------------


def test_cli_pass_dhan(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any) -> None:
    _dhan_env(monkeypatch)

    def builder(provider: str, **kwargs: object) -> DhanBroker:
        assert provider == "dhan"
        return DhanBroker.from_fetch(
            fetch=lambda *_a, **_k: (200, {"data": {"availabelBalance": 100.0}}),
            client_id="client-1",
            access_token="static-secret",
        )

    monkeypatch.setattr(check_connection_module, "build_broker_from_env", builder)

    assert (
        check_connection_module.main(["--broker", "dhan", "--env-file", _env_path(tmp_path)]) == 0
    )
    out = capsys.readouterr().out
    assert "=== DHAN ===" in out
    assert "environment=LIVE" in out
    assert "funds ok" in out
    assert "positions count=0" in out
    assert "PASS" in out


def test_cli_pass_reports_durable_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    _dhan_env(monkeypatch)
    monkeypatch.setattr(
        check_connection_module, "build_broker_from_env", lambda p, **k: _PassingBroker()
    )

    assert (
        check_connection_module.main(["--broker", "dhan", "--env-file", _env_path(tmp_path)]) == 0
    )
    out = capsys.readouterr().out
    assert "token_path=" in out and "dhan-token-state.json" in out
    assert "cooldown_path=" in out and "dhan-totp-cooldown.json" in out


# ---------------------------------------------------------------------------
# BLOCKED (TOTP cooldown) UX — the G6 headline behavior
# ---------------------------------------------------------------------------


def test_cli_blocked_prints_remaining_seconds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    _dhan_env(monkeypatch)
    monkeypatch.setattr(
        check_connection_module, "build_broker_from_env", lambda p, **k: _BlockedBroker()
    )

    assert (
        check_connection_module.main(["--broker", "dhan", "--env-file", _env_path(tmp_path)]) == 1
    )
    out = capsys.readouterr().out
    assert "BLOCKED: TOTP cooldown" in out
    assert "retry in 95s" in out
    assert "do not poll" in out
    assert "FAIL" not in out


# ---------------------------------------------------------------------------
# FAIL path
# ---------------------------------------------------------------------------


def test_cli_fail_reports_typed_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    _dhan_env(monkeypatch)
    monkeypatch.setattr(
        check_connection_module, "build_broker_from_env", lambda p, **k: _AuthFailBroker()
    )

    assert (
        check_connection_module.main(["--broker", "dhan", "--env-file", _env_path(tmp_path)]) == 1
    )
    out = capsys.readouterr().out
    assert "FAIL: AuthenticationError" in out
    assert "BLOCKED" not in out


def test_cli_fail_when_build_raises_before_connect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    _dhan_env(monkeypatch)

    def builder(provider: str, **kwargs: object) -> DhanBroker:
        raise AuthenticationError("missing live credential: DHAN_CLIENT_ID")

    monkeypatch.setattr(check_connection_module, "build_broker_from_env", builder)

    assert (
        check_connection_module.main(["--broker", "dhan", "--env-file", _env_path(tmp_path)]) == 1
    )
    assert "FAIL: AuthenticationError" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# both aggregation + env-file loading
# ---------------------------------------------------------------------------


def test_cli_both_aggregates_failures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    _dhan_env(monkeypatch)
    monkeypatch.setattr(
        check_connection_module, "build_broker_from_env", lambda p, **k: _AuthFailBroker()
    )

    assert (
        check_connection_module.main(["--broker", "both", "--env-file", _env_path(tmp_path)]) == 1
    )
    out = capsys.readouterr().out
    assert "=== DHAN ===" in out
    assert "=== UPSTOX ===" in out
    assert out.count("FAIL: AuthenticationError") == 2


def test_cli_single_upstox_reports_section(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "LIVE")
    monkeypatch.setattr(
        check_connection_module, "build_broker_from_env", lambda p, **k: _PassingBroker()
    )

    assert (
        check_connection_module.main(["--broker", "upstox", "--env-file", _env_path(tmp_path)]) == 0
    )
    out = capsys.readouterr().out
    assert "=== UPSTOX ===" in out
    assert "upstox-token-state.json" in out
    assert "PASS" in out


def test_cli_both_all_pass_returns_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "LIVE")
    monkeypatch.setattr(
        check_connection_module, "build_broker_from_env", lambda p, **k: _PassingBroker()
    )

    assert (
        check_connection_module.main(["--broker", "both", "--env-file", _env_path(tmp_path)]) == 0
    )
    out = capsys.readouterr().out
    assert "=== DHAN ===" in out
    assert "=== UPSTOX ===" in out
    assert out.count("PASS") == 2


def test_cli_malformed_env_file_reports_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    _dhan_env(monkeypatch)
    monkeypatch.setattr(
        check_connection_module, "build_broker_from_env", lambda p, **k: _PassingBroker()
    )
    env_file = tmp_path / "bad.env"
    env_file.write_text("NOT VALID=1\n")

    assert check_connection_module.main(["--broker", "dhan", "--env-file", str(env_file)]) == 0
    out = capsys.readouterr().out
    assert "env_file=(error" in out  # no traceback, check still runs
    assert "PASS" in out


def test_cli_loads_env_file_with_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    env_file = tmp_path / "creds.env"
    env_file.write_text("DHAN_ACCESS_TOKEN=from-file\n")
    seen: dict[str, str] = {}

    def builder(provider: str, **kwargs: object) -> _PassingBroker:
        seen["token"] = os.environ.get("DHAN_ACCESS_TOKEN", "")
        return _PassingBroker()

    monkeypatch.setattr(check_connection_module, "build_broker_from_env", builder)

    assert check_connection_module.main(["--broker", "dhan", "--env-file", str(env_file)]) == 0
    assert seen["token"] == "from-file"  # file loaded with override
    assert "env_file=" in capsys.readouterr().out


def test_cli_missing_env_file_is_not_fatal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    _dhan_env(monkeypatch)
    monkeypatch.setattr(
        check_connection_module, "build_broker_from_env", lambda p, **k: _PassingBroker()
    )

    missing = str(tmp_path / "nope.env")
    assert check_connection_module.main(["--broker", "dhan", "--env-file", missing]) == 0
    out = capsys.readouterr().out
    assert "env_file=(none" in out
    assert "PASS" in out
