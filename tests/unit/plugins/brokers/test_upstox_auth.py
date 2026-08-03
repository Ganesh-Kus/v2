"""Upstox auth — token store + refresh + TOTP path."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from plugins.brokers.common.totp_cooldown import TotpCooldownGuard, TotpRateLimitError
from plugins.brokers.upstox.auth import UpstoxTokenManager, UpstoxTokenStore
from plugins.brokers.upstox.config import UpstoxConfig


def test_upstox_token_store_reads_legacy_state_without_generation(tmp_path: Path) -> None:
    path = tmp_path / "legacy-upstox.json"
    path.write_text(
        '{"access_token":"legacy-access","refresh_token":"legacy-refresh","expires_at":9999999999}'
    )

    snap = UpstoxTokenStore(path).load()

    assert snap is not None
    assert snap.access_token == "legacy-access"
    assert snap.refresh_token == "legacy-refresh"
    assert snap.generation == 0
    assert snap.issued_at == 0.0


def test_upstox_token_store_roundtrip(tmp_path: Path) -> None:
    store = UpstoxTokenStore(tmp_path / "u.json")
    store.save(access_token="atok", refresh_token="rtok", expires_at=9_999_999_999.0)
    snap = store.load()
    assert snap is not None
    assert snap.access_token == "atok"
    assert snap.refresh_token == "rtok"
    assert store.is_valid()


def test_ensure_token_uses_existing(tmp_path: Path) -> None:
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        access_token="STATIC",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )
    mgr = UpstoxTokenManager(cfg)
    assert mgr.ensure_token() == "STATIC"


def test_ensure_token_refresh_when_expired(tmp_path: Path) -> None:
    store = UpstoxTokenStore(tmp_path / "u.json")
    store.save(access_token="old", refresh_token="refresh-me", expires_at=1.0)
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        access_token="",
        refresh_token="",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def fake_refresh(refresh_token: str) -> dict[str, Any]:
        assert refresh_token == "refresh-me"
        return {
            "access_token": "fresh",
            "refresh_token": "refresh-me",
            "expires_in": 86400,
        }

    mgr = UpstoxTokenManager(cfg, refresh_fn=fake_refresh)
    assert mgr.ensure_token() == "fresh"
    assert store.load() is not None
    assert store.load().access_token == "fresh"  # type: ignore[union-attr]


def test_ensure_token_refresh_broadcasts_to_registered_receivers(tmp_path: Path) -> None:
    store = UpstoxTokenStore(tmp_path / "u.json")
    store.save(access_token="old", refresh_token="refresh-me", expires_at=1.0)
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        access_token="",
        refresh_token="",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def fake_refresh(refresh_token: str) -> dict[str, Any]:
        return {"access_token": "fresh", "refresh_token": "refresh-me", "expires_in": 86400}

    mgr = UpstoxTokenManager(cfg, refresh_fn=fake_refresh)
    received: list[str] = []
    mgr.register_receiver(received.append)

    assert mgr.ensure_token() == "fresh"
    assert received == ["fresh"]


def test_ensure_token_reuses_valid_env_jwt_without_mint(tmp_path: Path) -> None:
    """Probe-before-mint: valid env JWT must not call TOTP."""
    import base64
    import json
    import time

    def _jwt(exp: float) -> str:
        h = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
        p = base64.urlsafe_b64encode(json.dumps({"exp": int(exp)}).encode()).decode().rstrip("=")
        return f"{h}.{p}.sig"

    token = _jwt(time.time() + 3600)
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        access_token=token,
        mobile="9999999999",
        pin="1212",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )
    mgr = UpstoxTokenManager(cfg)

    def boom() -> dict[str, Any]:
        raise AssertionError("must not mint when env JWT valid")

    mgr._totp_generate = boom  # type: ignore[method-assign]
    assert mgr.ensure_token() == token


def test_force_refresh_preserves_refresh_state_when_refresh_fails(tmp_path: Path) -> None:
    store = UpstoxTokenStore(tmp_path / "u.json")
    store.save(
        access_token="old",
        refresh_token="refresh-me",
        expires_at=1.0,
        generation=7,
        issued_at=123.0,
    )
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def failed_refresh(refresh_token: str) -> dict[str, Any]:
        raise RuntimeError("refresh unavailable")

    mgr = UpstoxTokenManager(cfg, store=store, refresh_fn=failed_refresh)
    with pytest.raises(RuntimeError, match="refresh unavailable"):
        mgr.ensure_token(force_refresh=True)

    snapshot = store.load()
    assert snapshot is not None
    assert snapshot.refresh_token == "refresh-me"
    assert snapshot.generation == 7
    assert snapshot.issued_at == 123.0


def test_preserved_refresh_token_can_recover_after_failed_force_refresh(tmp_path: Path) -> None:
    store = UpstoxTokenStore(tmp_path / "u.json")
    store.save(access_token="old", refresh_token="refresh-me", expires_at=1.0)
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )
    attempts = 0

    def refresh(refresh_token: str) -> dict[str, Any]:
        nonlocal attempts
        assert refresh_token == "refresh-me"
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary refresh failure")
        return {"access_token": "fresh", "refresh_token": "refresh-me", "expires_in": 60}

    mgr = UpstoxTokenManager(cfg, store=store, refresh_fn=refresh)
    with pytest.raises(RuntimeError, match="temporary refresh failure"):
        mgr.ensure_token(force_refresh=True)

    assert mgr.ensure_token(force_refresh=True) == "fresh"


def test_force_refresh_does_not_reuse_rejected_env_jwt(tmp_path: Path) -> None:
    import base64
    import json
    import time

    def _jwt(exp: float) -> str:
        h = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
        p = base64.urlsafe_b64encode(json.dumps({"exp": int(exp)}).encode()).decode().rstrip("=")
        return f"{h}.{p}.sig"

    bad = _jwt(time.time() + 3600)
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        access_token=bad,
        mobile="9999999999",
        pin="1212",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )
    guard = TotpCooldownGuard("upstox", 600.0, tmp_path / "cd.json")
    mgr = UpstoxTokenManager(cfg, cooldown=guard)
    mgr._totp_generate = lambda: {"access_token": "minted", "refresh_token": "", "expires_in": 60}  # type: ignore[method-assign]
    assert mgr.ensure_token(force_refresh=True) == "minted"


def test_rejected_stale_token_reuses_newer_durable_token(tmp_path: Path) -> None:
    store = UpstoxTokenStore(tmp_path / "u.json")
    store.save(access_token="token-b", refresh_token="", expires_at=9_999_999_999.0)
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )
    mgr = UpstoxTokenManager(cfg, store=store)
    mgr._totp_generate = lambda: (_ for _ in ()).throw(AssertionError("must not mint"))  # type: ignore[method-assign]

    assert mgr.ensure_token(rejected_token="token-a") == "token-b"


def test_rejected_current_token_mints_next_generation(tmp_path: Path) -> None:
    store = UpstoxTokenStore(tmp_path / "u.json")
    store.save(access_token="token-a", refresh_token="", expires_at=9_999_999_999.0)
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        mobile="9999999999",
        pin="1212",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )
    mgr = UpstoxTokenManager(cfg, store=store)
    mgr._totp_generate = lambda: {
        "access_token": "token-b",
        "refresh_token": "",
        "expires_in": 86400,
    }  # type: ignore[method-assign]

    assert mgr.ensure_token(rejected_token="token-a") == "token-b"
    state = __import__("json").loads(cfg.token_path.read_text())
    assert state["generation"] == 1
    assert state["access_token"] == "token-b"


def test_concurrent_force_refresh_is_single_flight(tmp_path: Path) -> None:
    config_kwargs = {
        "client_id": "c",
        "client_secret": "s",
        "mobile": "9999999999",
        "pin": "1212",
        "totp_secret": "JBSWY3DPEHPK3PXP",
        "token_path": tmp_path / "u.json",
        "cooldown_path": tmp_path / "cd.json",
    }
    calls = 0
    calls_lock = threading.Lock()

    def make_manager() -> UpstoxTokenManager:
        manager = UpstoxTokenManager(UpstoxConfig(**config_kwargs))

        def slow_generate() -> dict[str, Any]:
            nonlocal calls
            with calls_lock:
                calls += 1
            time.sleep(0.03)
            return {"access_token": "fresh", "refresh_token": "", "expires_in": 86400}

        manager._totp_generate = slow_generate  # type: ignore[method-assign]
        return manager

    managers = [make_manager() for _ in range(2)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda manager: manager.ensure_token(force_refresh=True),
                [managers[index % 2] for index in range(8)],
            )
        )

    assert results == ["fresh"] * 8
    assert calls == 1


def test_persistence_failure_releases_cooldown(tmp_path: Path) -> None:
    cooldown_path = tmp_path / "cd.json"
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        mobile="9999999999",
        pin="1212",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "u.json",
        cooldown_path=cooldown_path,
    )
    guard = TotpCooldownGuard("upstox", 600.0, cooldown_path)
    mgr = UpstoxTokenManager(cfg, cooldown=guard)
    mgr._totp_generate = lambda: {"access_token": "fresh", "refresh_token": "", "expires_in": 60}  # type: ignore[method-assign]
    mgr._store.save = lambda **kwargs: (_ for _ in ()).throw(OSError("disk full"))  # type: ignore[method-assign]

    with pytest.raises(OSError, match="disk full"):
        mgr.generate_via_totp()

    assert guard.remaining_cooldown_seconds() == 0.0


def test_non_rate_limit_failure_releases_cooldown(tmp_path: Path) -> None:
    cooldown_path = tmp_path / "cd.json"
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        mobile="9999999999",
        pin="1212",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "u.json",
        cooldown_path=cooldown_path,
    )
    guard = TotpCooldownGuard("upstox", 600.0, cooldown_path)
    mgr = UpstoxTokenManager(cfg, cooldown=guard)
    mgr._totp_generate = lambda: (_ for _ in ()).throw(RuntimeError("temporary network failure"))  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="temporary network failure"):
        mgr.generate_via_totp()

    assert guard.remaining_cooldown_seconds() == 0.0


def test_missing_totp_setup_does_not_create_cooldown(tmp_path: Path) -> None:
    cooldown_path = tmp_path / "cd.json"
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        token_path=tmp_path / "u.json",
        cooldown_path=cooldown_path,
    )
    guard = TotpCooldownGuard("upstox", 600.0, cooldown_path)
    mgr = UpstoxTokenManager(cfg, cooldown=guard)

    with pytest.raises(RuntimeError, match="TOTP unavailable"):
        mgr.generate_via_totp()

    assert not cooldown_path.exists()


def _totp_config(tmp_path: Path, **overrides: Any) -> UpstoxConfig:
    defaults: dict[str, Any] = {
        "client_id": "c",
        "client_secret": "s",
        "mobile": "9999999999",
        "pin": "1212",
        "totp_secret": "JBSWY3DPEHPK3PXP",
        "token_path": tmp_path / "u.json",
        "cooldown_path": tmp_path / "cd.json",
    }
    defaults.update(overrides)
    return UpstoxConfig(**defaults)


@pytest.mark.parametrize(
    "message",
    [
        "UDAPI100500 - Maximum number of OTP generation attempts exceeded. Please try after 10 min",
        "Too many requests. Please try again later.",
        "Rate limit exceeded. Please try after some time.",
        "Token generation is throttled. Please retry.",
        "cooldown active, try again after some time",
        "Please wait for 10 min before generating an OTP",
    ],
)
def test_totp_rate_limit_message_variants_raise(tmp_path: Path, message: str) -> None:
    """Any rate-limit phrasing must surface as TotpRateLimitError (with
    remaining seconds), not a generic RuntimeError masked by the CLI."""
    cfg = _totp_config(tmp_path)
    guard = TotpCooldownGuard("upstox", 600.0, tmp_path / "cd.json")
    mgr = UpstoxTokenManager(cfg, cooldown=guard)
    mgr._totp_generate = lambda: (_ for _ in ()).throw(RuntimeError(message))  # type: ignore[method-assign]

    with pytest.raises(TotpRateLimitError) as exc_info:
        mgr.generate_via_totp()
    assert exc_info.value.remaining_seconds > 0


def test_totp_rate_limit_error_carries_remaining_seconds(tmp_path: Path) -> None:
    """A TotpRateLimitError raised from _totp_generate (with no seconds) must
    be re-raised with a positive remaining_seconds, never 0s."""
    cfg = _totp_config(tmp_path)
    guard = TotpCooldownGuard("upstox", 600.0, tmp_path / "cd.json")
    mgr = UpstoxTokenManager(cfg, cooldown=guard)
    mgr._totp_generate = lambda: (_ for _ in ()).throw(  # type: ignore[method-assign]
        TotpRateLimitError("UDAPI100500 - too many requests")
    )

    with pytest.raises(TotpRateLimitError) as exc_info:
        mgr.generate_via_totp()
    assert exc_info.value.remaining_seconds > 0


def test_plain_rejection_does_not_self_impose_cooldown(tmp_path: Path) -> None:
    """A credential rejection (e.g. invalid PIN, please try again) must stay a
    plain RuntimeError and release the cooldown — never become a rate limit."""
    cfg = _totp_config(tmp_path)
    guard = TotpCooldownGuard("upstox", 600.0, tmp_path / "cd.json")
    mgr = UpstoxTokenManager(cfg, cooldown=guard)
    mgr._totp_generate = lambda: (_ for _ in ()).throw(  # type: ignore[method-assign]
        RuntimeError("Invalid PIN or TOTP, please try again")
    )

    with pytest.raises(RuntimeError, match="Invalid PIN or TOTP"):
        mgr.generate_via_totp()
    assert guard.remaining_cooldown_seconds() == 0.0


def test_totp_generate_blocked_by_cooldown(tmp_path: Path) -> None:
    cfg = UpstoxConfig(
        client_id="c",
        client_secret="s",
        mobile="9999999999",
        pin="1212",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "u.json",
        cooldown_path=tmp_path / "cd.json",
    )
    guard = TotpCooldownGuard("upstox", 600.0, tmp_path / "cd.json")
    guard.record_rate_limited()
    mgr = UpstoxTokenManager(cfg, cooldown=guard)

    def boom() -> dict[str, Any]:
        raise AssertionError("should not call totp")

    mgr._totp_generate = boom  # type: ignore[method-assign]
    with pytest.raises(TotpRateLimitError):
        mgr.generate_via_totp()
