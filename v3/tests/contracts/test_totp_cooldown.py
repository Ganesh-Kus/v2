"""WS-G3/G4 contract tests: durable TOTP cooldown guard + default durable token
paths (live-resilience plan Wave 2).

G3 — a cross-process ``TotpCooldownGuard`` persists ``last_attempt_at`` /
``last_success_at`` to ``runtime/{broker}-totp-cooldown.json`` under process +
file locks and raises ``TotpRateLimitError`` with ``remaining_seconds`` (no
polling, no hammering).

G4 — ``runtime/live.py`` factories default ``DHAN_TOKEN_PATH`` /
``UPSTOX_TOKEN_PATH`` to durable ``runtime/{broker}-token-state.json`` files so
probe-before-mint reuses a valid token across restarts.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tradex_v3.domain.errors import RateLimitError
from tradex_v3.infra.paths import (
    default_runtime_dir,
    default_token_state_path,
    default_totp_cooldown_path,
)
from tradex_v3.infra.token_lifecycle import DurableTokenManager, TokenMintResult
from tradex_v3.infra.totp_cooldown import TotpCooldownGuard, TotpRateLimitError
from tradex_v3.runtime import live as live_module

# ---------------------------------------------------------------------------
# Typed error model
# ---------------------------------------------------------------------------


def test_totp_rate_limit_error_carries_remaining_seconds_and_subclasses_rate_limit() -> None:
    exc = TotpRateLimitError("blocked", remaining_seconds=42.0)
    assert isinstance(exc, RateLimitError)  # v3 error model: an SDKError
    assert exc.remaining_seconds == 42.0


# ---------------------------------------------------------------------------
# Default state paths (G3 + G4)
# ---------------------------------------------------------------------------


def test_default_totp_cooldown_paths_live_in_v3_runtime_dir() -> None:
    dhan = default_totp_cooldown_path("dhan")
    assert dhan.name == "dhan-totp-cooldown.json"
    assert dhan.parent == default_runtime_dir()
    assert dhan.parent.name == "runtime"
    assert "v3" in str(dhan)  # inside the v3 tree, never the repo root
    assert default_totp_cooldown_path("upstox").name == "upstox-totp-cooldown.json"


def test_default_token_state_paths_live_in_v3_runtime_dir() -> None:
    dhan = default_token_state_path("dhan")
    assert dhan.name == "dhan-token-state.json"
    assert dhan.parent == default_runtime_dir()
    assert default_token_state_path("upstox").name == "upstox-token-state.json"


# ---------------------------------------------------------------------------
# TotpCooldownGuard — blocking semantics
# ---------------------------------------------------------------------------


def test_acquire_attempt_blocks_second_attempt_with_remaining_seconds(
    tmp_path: Path,
) -> None:
    guard = TotpCooldownGuard("dhan", cooldown_seconds=120.0, state_path=tmp_path / "cd.json")
    reserved_at = guard.acquire_attempt()  # no prior state -> allowed
    assert reserved_at > 0

    with pytest.raises(TotpRateLimitError) as excinfo:
        guard.acquire_attempt()
    assert 0 < excinfo.value.remaining_seconds <= 120.0
    assert "cooldown" in str(excinfo.value).lower()


def test_acquire_attempt_allowed_after_window_elapses(tmp_path: Path) -> None:
    guard = TotpCooldownGuard("dhan", cooldown_seconds=0.05, state_path=tmp_path / "cd.json")
    guard.acquire_attempt()
    with pytest.raises(TotpRateLimitError):
        guard.acquire_attempt()
    time.sleep(0.1)
    guard.acquire_attempt()  # window elapsed -> allowed again


def test_release_attempt_clears_reservation(tmp_path: Path) -> None:
    guard = TotpCooldownGuard("dhan", cooldown_seconds=120.0, state_path=tmp_path / "cd.json")
    reserved_at = guard.acquire_attempt()
    guard.release_attempt(reserved_at)
    assert guard.remaining_cooldown_seconds() == 0.0
    guard.acquire_attempt()  # a failed attempt (network error) must not count


def test_record_rate_limited_blocks_following_attempts(tmp_path: Path) -> None:
    guard = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=tmp_path / "cd.json")
    guard.record_rate_limited()
    with pytest.raises(TotpRateLimitError):
        guard.acquire_attempt()


def test_record_success_starts_window_then_expires(tmp_path: Path) -> None:
    guard = TotpCooldownGuard("upstox", cooldown_seconds=0.05, state_path=tmp_path / "cd.json")
    guard.record_success()
    assert guard.remaining_cooldown_seconds() > 0.0
    with pytest.raises(TotpRateLimitError):
        guard.acquire_attempt()
    time.sleep(0.1)
    guard.acquire_attempt()  # Dhan/Upstox windows apply after success too


def test_remaining_is_zero_and_check_allowed_without_attempts(tmp_path: Path) -> None:
    guard = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=tmp_path / "cd.json")
    assert guard.remaining_cooldown_seconds() == 0.0
    guard.check_allowed()  # no raise


def test_for_broker_returns_shared_instance(tmp_path: Path) -> None:
    # Uses the broker default cooldown so the singleton is created with the
    # production configuration (120s Dhan / 600s Upstox).
    first = TotpCooldownGuard.for_broker("dhan")
    second = TotpCooldownGuard.for_broker("dhan")
    assert first is second
    assert first._cooldown_seconds == 120.0


# ---------------------------------------------------------------------------
# Durability: state persists across instances/processes (cross-process guard)
# ---------------------------------------------------------------------------


def test_guard_state_persists_across_instances(tmp_path: Path) -> None:
    state = tmp_path / "cd.json"
    first = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=state)
    first.record_rate_limited()

    # A fresh instance (a different manager/process) reads the same state file.
    second = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=state)
    with pytest.raises(TotpRateLimitError) as excinfo:
        second.acquire_attempt()
    assert excinfo.value.remaining_seconds > 0


def test_legacy_rate_limited_at_field_is_migrated(tmp_path: Path) -> None:
    state = tmp_path / "cd.json"
    state.write_text(json.dumps({"rate_limited_at": time.time()}))
    guard = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=state)
    with pytest.raises(TotpRateLimitError):
        guard.acquire_attempt()


# ---------------------------------------------------------------------------
# DurableTokenManager + cooldown wiring
# ---------------------------------------------------------------------------


def test_manager_mint_records_success_and_blocks_repeat_within_window(
    tmp_path: Path,
) -> None:
    guard = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=tmp_path / "cd.json")
    minted = [0]

    def mint() -> TokenMintResult:
        minted[0] += 1
        return TokenMintResult(token=f"tok-{minted[0]}", expires_at=None)

    manager = DurableTokenManager(tmp_path / "token.json", mint=mint, cooldown=guard)
    assert manager.ensure_token() == "tok-1"
    assert minted[0] == 1
    # The successful mint opened the window; a forced re-mint is blocked.
    with pytest.raises(TotpRateLimitError) as excinfo:
        manager.ensure_token(force_refresh=True)
    assert excinfo.value.remaining_seconds > 0
    # Probe-before-mint: a valid durable token is reused WITHOUT touching the guard.
    assert manager.ensure_token() == "tok-1"
    assert minted[0] == 1


def test_manager_rate_limited_mint_records_and_reblocks(tmp_path: Path) -> None:
    guard = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=tmp_path / "cd.json")

    def mint() -> TokenMintResult:
        raise RateLimitError("cooldown active, try again after some time")

    manager = DurableTokenManager(tmp_path / "token.json", mint=mint, cooldown=guard)
    with pytest.raises(RateLimitError):
        manager.ensure_token()
    # The failed mint persisted a rate-limit; the next attempt fails fast with
    # the typed cooldown error instead of hitting the provider again.
    with pytest.raises(TotpRateLimitError) as excinfo:
        manager.ensure_token(force_refresh=True)
    assert excinfo.value.remaining_seconds > 0


def test_rejected_token_mint_is_also_cooldown_guarded(tmp_path: Path) -> None:
    """Even a definitive 401 cannot mint inside the cooldown window (D-22
    invariant: the guard is the broker-mint gate, not just the plain path)."""
    guard = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=tmp_path / "cd.json")
    minted = [0]

    def mint() -> TokenMintResult:
        minted[0] += 1
        return TokenMintResult(token=f"tok-{minted[0]}", expires_at=None)

    manager = DurableTokenManager(tmp_path / "token.json", mint=mint, cooldown=guard)
    t1 = manager.ensure_token()
    with pytest.raises(TotpRateLimitError):
        manager.ensure_token(rejected_token=t1)
    assert minted[0] == 1  # no second mint was attempted


def test_manager_without_cooldown_is_unaffected(tmp_path: Path) -> None:
    manager = DurableTokenManager(tmp_path / "token.json", mint=lambda: "plain-token")
    assert manager.ensure_token() == "plain-token"
    assert manager.ensure_token(force_refresh=True) == "plain-token"


# ---------------------------------------------------------------------------
# runtime/live.py factory wiring (G4)
# ---------------------------------------------------------------------------


def test_dhan_token_manager_defaults_to_durable_path_and_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DHAN_PIN", "1234")
    monkeypatch.setenv("DHAN_TOTP_SECRET", "JBSWY3DPEHPK3PXP")
    monkeypatch.delenv("DHAN_TOKEN_PATH", raising=False)

    manager = live_module._dhan_token_manager(lambda *_a, **_k: (200, {}), "client-1")

    assert isinstance(manager, DurableTokenManager)
    assert manager._path == default_token_state_path("dhan")  # durable by default
    assert manager._cooldown is not None
    assert manager._cooldown._broker == "dhan"
    assert manager._cooldown._cooldown_seconds == 120.0


def test_dhan_token_manager_respects_env_path_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DHAN_PIN", "1234")
    monkeypatch.setenv("DHAN_TOTP_SECRET", "JBSWY3DPEHPK3PXP")
    monkeypatch.setenv("DHAN_TOKEN_PATH", str(tmp_path / "custom.json"))

    manager = live_module._dhan_token_manager(lambda *_a, **_k: (200, {}), "client-1")

    assert manager._path == tmp_path / "custom.json"


def test_dhan_token_manager_cooldown_blocks_second_mint_through_live_wiring(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DHAN_PIN", "1234")
    monkeypatch.setenv("DHAN_TOTP_SECRET", "JBSWY3DPEHPK3PXP")
    # Hermetic: pin the durable token state to tmp (probe-before-mint would
    # otherwise reuse any stale token persisted to the default runtime path).
    monkeypatch.setenv("DHAN_TOKEN_PATH", str(tmp_path / "dhan-token.json"))
    guard = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=tmp_path / "cd.json")
    minted = [0]

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        if "generateAccessToken" in url:
            minted[0] += 1
            return 200, {"status": "success", "data": {"accessToken": f"tok-{minted[0]}"}}
        return 200, {}

    manager = live_module._dhan_token_manager(fetch, "client-1", cooldown=guard)

    assert manager.ensure_token() == "tok-1"
    with pytest.raises(TotpRateLimitError):
        manager.ensure_token(force_refresh=True)
    assert minted[0] == 1  # the blocked attempt never hit the provider


def test_upstox_token_manager_defaults_to_durable_path_and_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UPSTOX_API_KEY", "api-key")
    monkeypatch.setenv("UPSTOX_API_SECRET", "api-secret")
    monkeypatch.setenv("UPSTOX_REFRESH_TOKEN", "refresh-1")
    monkeypatch.delenv("UPSTOX_TOKEN_PATH", raising=False)

    manager = live_module._upstox_token_manager(lambda *_a, **_k: (200, {}), "LIVE")

    assert isinstance(manager, DurableTokenManager)
    assert manager._path == default_token_state_path("upstox")
    assert manager._cooldown is not None
    assert manager._cooldown._broker == "upstox"
    assert manager._cooldown._cooldown_seconds == 600.0
