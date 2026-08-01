"""WS-D contract tests: token generation-aware lifecycle (N2) — stale-401 reuse, 401-once."""

from __future__ import annotations

from tradex_v3.infra.token_lifecycle import DurableTokenManager, TokenLifecyclePort


class _Totp:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self) -> str:
        self.calls += 1
        return f"otp-{self.calls}"


def _manager(tmp_path: object, totp: _Totp | None = None) -> DurableTokenManager:
    import pathlib

    return DurableTokenManager(
        state_path=pathlib.Path(str(tmp_path)) / "token.json",
        totp=totp or _Totp(),
    )


def test_ensure_token_mints_and_persists(tmp_path: object) -> None:
    manager = _manager(tmp_path)
    token = manager.ensure_token()
    assert token.startswith("gen-1")
    assert manager.current() == token
    # A second mint advances the generation.
    token2 = manager.ensure_token(force_refresh=True)
    assert token2 != token


def test_stale_rejected_token_is_reused_not_minted(tmp_path: object) -> None:
    totp = _Totp()
    manager = _manager(tmp_path, totp)
    t1 = manager.ensure_token()
    t2 = manager.ensure_token()  # current is t2 (force refresh via new mint)
    assert t2 != t1
    # A 401 for the OLD token (t1) must NOT mint — reuse current durable generation.
    reused = manager.ensure_token(rejected_token=t1)
    assert reused == t2
    assert totp.calls == 0  # no new TOTP for a stale rejection


def test_current_rejected_token_mints_new_generation(tmp_path: object) -> None:
    totp = _Totp()
    manager = _manager(tmp_path, totp)
    t1 = manager.ensure_token()
    minted = manager.ensure_token(rejected_token=t1)
    assert minted != t1
    assert totp.calls == 1


def test_port_protocol_shape(tmp_path: object) -> None:
    manager = _manager(tmp_path)
    assert isinstance(manager, TokenLifecyclePort)
