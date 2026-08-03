"""check_connection CLI — TOTP cooldown UX contract tests.

On TotpRateLimitError the CLI must print the remaining cooldown seconds
and return a clean failure exit (no generic FAIL, no stack trace). Both
delivery paths are covered: the ``_last_auth_error`` branch after
``authenticate()`` returns False, and the ``except Exception`` branch when
authenticate() raises the rate-limit error directly.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from plugins.brokers.common.totp_cooldown import TotpRateLimitError
from tradex import check_connection as cc


class _FakeConnection:
    def __init__(self, last_auth_error: Exception | None = None) -> None:
        self.config = SimpleNamespace(
            token_path="runtime/fake-token.json",
            cooldown_path="runtime/fake-cooldown.json",
        )
        self._last_auth_error = last_auth_error


class _FakeGateway:
    def __init__(
        self,
        *,
        auth_error: Exception | None = None,
        raise_on_authenticate: Exception | None = None,
    ) -> None:
        self.connection = _FakeConnection(last_auth_error=auth_error)
        self._raise_on_authenticate = raise_on_authenticate

    def connect(self) -> None:
        pass

    def _authenticate(self) -> bool:
        if self._raise_on_authenticate is not None:
            raise self._raise_on_authenticate
        return False

    def close(self) -> None:
        pass


@pytest.fixture
def fake_dhan(monkeypatch: pytest.MonkeyPatch) -> None:
    """Route _check's DhanGateway construction to the fake."""

    def _factory(config: object = None) -> _FakeGateway:
        return _FakeGateway()

    monkeypatch.setattr(cc, "DhanGateway", _factory)
    monkeypatch.setattr(cc.DhanConfig, "from_env", lambda: None)


@pytest.fixture
def fake_upstox(monkeypatch: pytest.MonkeyPatch) -> None:
    """Route _check's UpstoxGateway construction to the fake."""

    def _factory(config: object = None) -> _FakeGateway:
        return _FakeGateway()

    monkeypatch.setattr(cc, "UpstoxGateway", _factory)
    monkeypatch.setattr(cc.UpstoxConfig, "from_env", lambda: None)


def test_rate_limit_via_last_auth_error_prints_remaining_seconds(
    fake_dhan: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    err = TotpRateLimitError("Dhan token rate limit", remaining_seconds=73)
    monkeypatch.setattr(cc, "DhanGateway", lambda config=None: _FakeGateway(auth_error=err))

    ok = cc._check("dhan")
    out = capsys.readouterr().out

    assert ok is False
    assert "BLOCKED: TOTP cooldown — retry in 73s" in out
    assert "FAIL" not in out


def test_rate_limit_raised_from_authenticate_prints_remaining_seconds(
    fake_dhan: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    err = TotpRateLimitError("cooldown active; retry in 119s", remaining_seconds=119)
    monkeypatch.setattr(
        cc, "DhanGateway", lambda config=None: _FakeGateway(raise_on_authenticate=err)
    )

    ok = cc._check("dhan")
    out = capsys.readouterr().out

    assert ok is False
    assert "BLOCKED: TOTP cooldown — retry in 119s" in out
    assert "FAIL" not in out


def test_generic_auth_error_still_reports_fail(
    fake_dhan: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        cc,
        "DhanGateway",
        lambda config=None: _FakeGateway(
            auth_error=RuntimeError("Dhan force refresh failed: TOTP unavailable or rejected")
        ),
    )

    ok = cc._check("dhan")
    out = capsys.readouterr().out

    assert ok is False
    assert "FAIL: authenticate returned False" in out
    assert "BLOCKED" not in out


def test_rate_limit_message_from_generate_reaches_cli(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """End-to-end: a rate-limit phrasing must surface as BLOCKED, not a
    generic 'TOTP unavailable or rejected' RuntimeError."""

    def _factory(config: object = None) -> _FakeGateway:
        err = TotpRateLimitError(
            "Rate limit exceeded. Please try again later.", remaining_seconds=45
        )
        return _FakeGateway(raise_on_authenticate=err)

    monkeypatch.setattr(cc, "DhanGateway", _factory)
    monkeypatch.setattr(cc.DhanConfig, "from_env", lambda: None)

    ok = cc._check("dhan")
    out = capsys.readouterr().out

    assert ok is False
    assert "BLOCKED: TOTP cooldown — retry in 45s" in out
    assert "TOTP unavailable or rejected" not in out


def test_upstox_rate_limit_via_last_auth_error_prints_remaining_seconds(
    fake_upstox: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    err = TotpRateLimitError("UDAPI100500 - too many requests", remaining_seconds=431)
    monkeypatch.setattr(cc, "UpstoxGateway", lambda config=None: _FakeGateway(auth_error=err))

    ok = cc._check("upstox")
    out = capsys.readouterr().out

    assert ok is False
    assert "BLOCKED: TOTP cooldown — retry in 431s" in out
    assert "FAIL" not in out


def test_upstox_rate_limit_raised_from_authenticate_prints_remaining_seconds(
    fake_upstox: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    err = TotpRateLimitError(
        "Rate limit exceeded. Please try after some time.", remaining_seconds=540
    )
    monkeypatch.setattr(
        cc, "UpstoxGateway", lambda config=None: _FakeGateway(raise_on_authenticate=err)
    )

    ok = cc._check("upstox")
    out = capsys.readouterr().out

    assert ok is False
    assert "BLOCKED: TOTP cooldown — retry in 540s" in out
    assert "FAIL" not in out


def test_upstox_generic_auth_error_still_reports_fail(
    fake_upstox: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        cc,
        "UpstoxGateway",
        lambda config=None: _FakeGateway(
            auth_error=RuntimeError("Upstox authenticate failed: no token/refresh/TOTP")
        ),
    )

    ok = cc._check("upstox")
    out = capsys.readouterr().out

    assert ok is False
    assert "FAIL: authenticate returned False" in out
    assert "BLOCKED" not in out
