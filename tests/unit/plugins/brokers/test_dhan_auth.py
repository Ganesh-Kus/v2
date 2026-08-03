"""Dhan auth — TOTP auto-token with cooldown + JSON token store."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from plugins.brokers.common.constants import DEFAULT_TOKEN_TTL_SECONDS
from plugins.brokers.common.totp_cooldown import TotpCooldownGuard, TotpRateLimitError
from plugins.brokers.dhan.auth import DhanTokenManager, DhanTokenStore, DhanTotpClient
from plugins.brokers.dhan.config import _REPO_RUNTIME, DhanConfig


def test_default_token_ttl_matches_shared_constant() -> None:
    assert DhanConfig().token_ttl_seconds == DEFAULT_TOKEN_TTL_SECONDS


def test_env_relative_token_paths_anchor_to_repository_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DHAN_TOKEN_PATH", "runtime/custom-token.json")
    monkeypatch.setenv("DHAN_COOLDOWN_PATH", "runtime/custom-cooldown.json")

    config = DhanConfig.from_env()

    assert config.token_path == (_REPO_RUNTIME.parent / "runtime/custom-token.json").resolve()
    assert config.cooldown_path == (_REPO_RUNTIME.parent / "runtime/custom-cooldown.json").resolve()


def test_env_absolute_token_paths_are_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DHAN_TOKEN_PATH", "/tmp/custom-token.json")
    monkeypatch.setenv("DHAN_COOLDOWN_PATH", "/tmp/custom-cooldown.json")

    config = DhanConfig.from_env()

    assert config.token_path == Path("/tmp/custom-token.json")
    assert config.cooldown_path == Path("/tmp/custom-cooldown.json")


def test_token_store_reads_legacy_state_without_generation(tmp_path: Path) -> None:
    path = tmp_path / "legacy-dhan.json"
    path.write_text('{"access_token":"legacy-access","expires_at":9999999999}')

    store = DhanTokenStore(path)

    assert store.load() == "legacy-access"
    snapshot = store.snapshot()
    assert snapshot is not None
    assert snapshot.generation == 0
    assert snapshot.issued_at == 0.0


def test_token_store_roundtrip(tmp_path: Path) -> None:
    store = DhanTokenStore(tmp_path / "token.json")
    store.save("abc-token", expires_at=9_999_999_999.0)
    assert store.load() == "abc-token"
    assert store.is_valid()


def test_token_store_expired(tmp_path: Path) -> None:
    store = DhanTokenStore(tmp_path / "token.json")
    store.save("old", expires_at=1.0)
    assert store.is_valid() is False


def test_totp_generate_posts_credentials(tmp_path: Path) -> None:
    cfg = DhanConfig(
        client_id="CID",
        pin="1234",
        totp_secret="JBSWY3DPEHPK3PXP",
        access_token="",
        token_path=tmp_path / "t.json",
        cooldown_path=tmp_path / "cd.json",
    )
    calls: list[dict[str, Any]] = []

    def fake_post(url: str, data: dict[str, str], timeout: float) -> dict[str, Any]:
        calls.append({"url": url, "data": data})
        return {"status": "success", "data": {"accessToken": "NEWTOK"}}

    client = DhanTotpClient(
        cfg, http_post=fake_post, cooldown=TotpCooldownGuard("dhan", 1.0, tmp_path / "cd.json")
    )
    token = client.generate()
    assert token == "NEWTOK"
    assert calls[0]["data"]["dhanClientId"] == "CID"
    assert "totp" in calls[0]["data"]


def test_malformed_response_releases_cooldown(tmp_path: Path) -> None:
    cfg = DhanConfig(
        client_id="CID",
        pin="1234",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "t.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def malformed_post(url: str, data: dict[str, str], timeout: float) -> Any:
        return ["not", "a", "mapping"]

    guard = TotpCooldownGuard("dhan", 60.0, tmp_path / "cd.json")
    client = DhanTotpClient(cfg, http_post=malformed_post, cooldown=guard)
    with pytest.raises(AttributeError):
        client.generate()

    assert guard.remaining_cooldown_seconds() == 0.0


def test_non_rate_limit_failure_releases_cooldown(tmp_path: Path) -> None:
    cfg = DhanConfig(
        client_id="CID",
        pin="1234",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "t.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def failed_post(url: str, data: dict[str, str], timeout: float) -> dict[str, Any]:
        raise RuntimeError("temporary network failure")

    guard = TotpCooldownGuard("dhan", 60.0, tmp_path / "cd.json")
    client = DhanTotpClient(cfg, http_post=failed_post, cooldown=guard)
    with pytest.raises(RuntimeError, match="temporary network failure"):
        client.generate()

    assert guard.remaining_cooldown_seconds() == 0.0


@pytest.mark.parametrize(
    "body",
    [
        {"status": "error", "errorMessage": "Invalid TOTP", "errorCode": "DH-901"},
        {
            "status": "error",
            "data": {"errorMessage": "Invalid TOTP", "errorCode": "DH-901"},
        },
    ],
)
def test_totp_camel_case_rejection_is_not_masked(tmp_path: Path, body: dict[str, Any]) -> None:
    cfg = DhanConfig(
        client_id="CID",
        pin="1234",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "t.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def fake_post(url: str, data: dict[str, str], timeout: float) -> dict[str, Any]:
        return body

    guard = TotpCooldownGuard("dhan", 60.0, tmp_path / "cd.json")
    client = DhanTotpClient(cfg, http_post=fake_post, cooldown=guard)

    assert client.generate() is None
    assert guard.remaining_cooldown_seconds() == 0.0


def test_totp_rate_limit_message_raises(tmp_path: Path) -> None:
    cfg = DhanConfig(
        client_id="CID",
        pin="1234",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "t.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def fake_post(url: str, data: dict[str, str], timeout: float) -> dict[str, Any]:
        return {"status": "error", "message": "You can generate token only once every 2 minutes"}

    client = DhanTotpClient(
        cfg, http_post=fake_post, cooldown=TotpCooldownGuard("dhan", 60.0, tmp_path / "cd.json")
    )
    with pytest.raises(TotpRateLimitError):
        client.generate()


@pytest.mark.parametrize(
    "message",
    [
        "Rate limit exceeded. Please try again later.",
        "Too many attempts. Please try after some time.",
        "Token generation is throttled. Retry in 2 minutes.",
        "Token can be generated only once every 2 minutes",  # phrasing variant
        "ONCE EVERY 2 MINUTES",  # case-insensitive
        "cooldown active, try again after some time",
    ],
)
def test_totp_rate_limit_message_variants_raise(tmp_path: Path, message: str) -> None:
    """Any rate-limit phrasing must raise TotpRateLimitError (with remaining
    seconds), not be masked into a generic TOTP rejection."""
    cfg = DhanConfig(
        client_id="CID",
        pin="1234",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "t.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def fake_post(url: str, data: dict[str, str], timeout: float) -> dict[str, Any]:
        return {"status": "error", "message": message}

    client = DhanTotpClient(
        cfg, http_post=fake_post, cooldown=TotpCooldownGuard("dhan", 60.0, tmp_path / "cd.json")
    )
    with pytest.raises(TotpRateLimitError) as exc_info:
        client.generate()
    assert exc_info.value.remaining_seconds > 0


def test_non_rate_limit_error_releases_cooldown_and_returns_none(tmp_path: Path) -> None:
    """A plain rejection (no rate-limit marker) must return None and release
    the cooldown — never self-impose a cooldown for a credential error like
    'Invalid PIN, please try again'."""
    cfg = DhanConfig(
        client_id="CID",
        pin="1234",
        totp_secret="JBSWY3DPEHPK3PXP",
        token_path=tmp_path / "t.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def fake_post(url: str, data: dict[str, str], timeout: float) -> dict[str, Any]:
        return {"status": "error", "message": "Invalid PIN, please try again"}

    guard = TotpCooldownGuard("dhan", 60.0, tmp_path / "cd.json")
    client = DhanTotpClient(cfg, http_post=fake_post, cooldown=guard)

    assert client.generate() is None
    assert guard.remaining_cooldown_seconds() == 0.0


def test_ensure_token_mint_broadcasts_to_registered_receivers(tmp_path: Path) -> None:
    cfg = DhanConfig(
        client_id="CID",
        pin="1234",
        totp_secret="JBSWY3DPEHPK3PXP",
        access_token="",
        token_path=tmp_path / "t.json",
        cooldown_path=tmp_path / "cd.json",
    )

    def fake_post(url: str, data: dict[str, Any], timeout: float) -> dict[str, Any]:
        return {"status": "success", "data": {"accessToken": "MINTED-TOK"}}

    totp = DhanTotpClient(
        cfg, http_post=fake_post, cooldown=TotpCooldownGuard("dhan", 1.0, tmp_path / "cd.json")
    )
    manager = DhanTokenManager(cfg, totp=totp)

    received: list[str] = []
    manager.register_receiver(received.append)

    token = manager.ensure_token()

    assert token == "MINTED-TOK"
    assert received == ["MINTED-TOK"]
