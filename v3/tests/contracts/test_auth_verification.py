"""WS-G5 contract tests: auth-verification funds probe + DH-906 handling
(live-resilience plan Wave 3).

G5 — the funds probe (``verify_connection``) treats a token-rejection signal
(401/403, DH-901/DH-906, Invalid Token, Invalid_Authentication, UDAPI100050,
Unauthorized) as a durable-token rejection: it mints a new generation exactly
once via ``ensure_token(rejected_token=...)`` and retries the probe once.
Non-token errors (404, 5xx, Cloudflare 1010) re-raise WITHOUT minting.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tradex_v3.brokers.provider_common import (
    is_token_rejection_error,
    require_success,
)
from tradex_v3.domain.errors import AuthenticationError, BrokerUnavailableError
from tradex_v3.infra.totp_cooldown import TotpCooldownGuard, TotpRateLimitError
from tradex_v3.runtime.live import build_dhan_from_env, build_upstox_from_env

# ---------------------------------------------------------------------------
# Token-rejection classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "Dhan funds failed with HTTP 400: {'errorMessage': 'Invalid Token DH-906'}",
        "Dhan funds failed with HTTP 401: {'errors': [{'code': 'Invalid_Authentication'}]}",
        "Dhan funds failed with HTTP 400: DH-901",
        "Dhan funds failed with HTTP 403: {'error': 'forbidden'}",
        "Upstox funds failed with HTTP 401: {'errors': [{'code': 'UDAPI100050'}]}",
        "Upstox quote failed with HTTP 400: {'errors': [{'message': 'Invalid Token'}]}",
        "Upstox quote failed with HTTP 400: invalid_token",
        "Dhan funds failed with HTTP 401: Unauthorized",
    ],
)
def test_is_token_rejection_error_marks_auth_signals(message: str) -> None:
    assert is_token_rejection_error(RuntimeError(message)) is True


@pytest.mark.parametrize(
    "message",
    [
        "Dhan funds failed with HTTP 404: {'error': 'not found'}",
        "Dhan history failed with HTTP 500: {'error': 'upstream'}",
        "Upstox quote failed with HTTP 503: service unavailable",
        "live provider request failed",  # Cloudflare/urllib WAF block — not a token issue
        "Dhan quote failed with HTTP 429: rate limit",
        "circuit open for GET https://api.dhan.co/v2/fundlimit",
    ],
)
def test_is_token_rejection_error_ignores_non_auth_signals(message: str) -> None:
    assert is_token_rejection_error(RuntimeError(message)) is False


def test_require_success_maps_dh906_body_to_authentication_error() -> None:
    with pytest.raises(AuthenticationError):
        require_success(400, {"errorMessage": "Invalid Token: DH-906"}, "Dhan funds")


def test_require_success_maps_invalid_token_marker_to_authentication_error() -> None:
    with pytest.raises(AuthenticationError):
        require_success(400, {"errors": [{"message": "Invalid Token"}]}, "Upstox funds")


def test_require_success_keeps_plain_4xx_as_broker_error() -> None:
    with pytest.raises(BrokerUnavailableError):
        require_success(400, {"error": "bad request"}, "Dhan funds")
    with pytest.raises(BrokerUnavailableError):
        require_success(404, {"error": "missing"}, "Dhan history")


# ---------------------------------------------------------------------------
# Dhan verify_connection flow
# ---------------------------------------------------------------------------


def _seed_token(path: Path, token: str, *, refresh_token: str | None = None) -> None:
    path.write_text(
        json.dumps(
            {
                "generation": 1,
                "token": token,
                "issued_at": "2026-08-02T00:00:00+00:00",
                "expires_at": None,
                "refresh_token": refresh_token,
            }
        )
    )


def _dhan_fetch(
    *, reject_status: int = 400, reject_body: object | None = None
) -> tuple[
    list[tuple[str, str, dict[str, object]]],
    object,
]:
    """Dhan fetch: mint on ``generateAccessToken``, reject the OLD token on
    funds, accept the NEW token. Records every call."""
    calls: list[tuple[str, str, dict[str, object]]] = []
    minted = iter(["tok-2"])
    rejected: object = reject_body or {"errorMessage": "Invalid Token: DH-906"}

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        if "generateAccessToken" in url:
            return 200, {"status": "success", "data": {"accessToken": next(minted)}}
        auth = str((kwargs.get("headers") or {}).get("access-token", ""))
        if auth == "tok-2":
            return 200, {"data": {"availabelBalance": 100.0}}
        return reject_status, rejected

    return calls, fetch


def _dhan_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    token_path: Path | None = None,
) -> TotpCooldownGuard:
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_PIN", "1234")
    monkeypatch.setenv("DHAN_TOTP_SECRET", "JBSWY3DPEHPK3PXP")
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("DHAN_TOKEN_PATH", str(token_path or tmp_path / "dhan-token.json"))
    monkeypatch.delenv("DHAN_REFRESH_BUFFER_MINUTES", raising=False)
    return TotpCooldownGuard("dhan", cooldown_seconds=0.0, state_path=tmp_path / "dhan-cd.json")


def test_dhan_verify_connection_succeeds_with_static_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "static-secret")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    monkeypatch.delenv("DHAN_PIN", raising=False)
    monkeypatch.delenv("DHAN_TOTP_SECRET", raising=False)
    monkeypatch.delenv("DHAN_TOKEN_PATH", raising=False)
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        return 200, {"data": {"availabelBalance": 100.0}}

    broker = build_dhan_from_env(fetch=fetch)
    broker.connect()

    assert broker.verify_connection() is True
    assert any("/fundlimit" in url for _, url, _ in calls)


def test_dhan_verify_connection_refreshes_once_on_dh906(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token_path = tmp_path / "dhan-token.json"
    _seed_token(token_path, "tok-1")
    guard = _dhan_env(monkeypatch, tmp_path, token_path=token_path)
    calls, fetch = _dhan_fetch(reject_status=400)

    broker = build_dhan_from_env(fetch=fetch, cooldown=guard)
    broker.connect()

    assert broker.verify_connection() is True
    # The DH-906 rejection minted exactly ONE new generation.
    mint_urls = [url for _, url, _ in calls if "generateAccessToken" in url]
    assert len(mint_urls) == 1
    fund_calls = [call for call in calls if "/fundlimit" in call[1]]
    assert len(fund_calls) == 2  # probe + retry with the fresh token


def test_dhan_verify_connection_refreshes_once_on_invalid_token_401(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token_path = tmp_path / "dhan-token.json"
    _seed_token(token_path, "tok-1")
    guard = _dhan_env(monkeypatch, tmp_path, token_path=token_path)
    calls, fetch = _dhan_fetch(reject_status=401)

    broker = build_dhan_from_env(fetch=fetch, cooldown=guard)
    broker.connect()

    assert broker.verify_connection() is True
    mint_urls = [url for _, url, _ in calls if "generateAccessToken" in url]
    assert len(mint_urls) == 1
    fund_calls = [call for call in calls if "/fundlimit" in call[1]]
    assert len(fund_calls) == 2


def test_dhan_verify_connection_does_not_mint_on_non_token_4xx(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token_path = tmp_path / "dhan-token.json"
    _seed_token(token_path, "tok-1")
    _dhan_env(monkeypatch, tmp_path, token_path=token_path)
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        return 404, {"error": "not found"}

    broker = build_dhan_from_env(fetch=fetch)
    broker.connect()

    with pytest.raises(BrokerUnavailableError):
        broker.verify_connection()
    assert not any("generateAccessToken" in url for _, url, _ in calls)  # never minted


def test_dhan_verify_connection_without_token_manager_raises_on_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "static-secret")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    monkeypatch.delenv("DHAN_PIN", raising=False)
    monkeypatch.delenv("DHAN_TOTP_SECRET", raising=False)
    monkeypatch.delenv("DHAN_TOKEN_PATH", raising=False)

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        return 400, {"errorMessage": "Invalid Token: DH-906"}

    broker = build_dhan_from_env(fetch=fetch)
    broker.connect()

    with pytest.raises(AuthenticationError):
        broker.verify_connection()


def test_dhan_verify_connection_bounds_mints_when_every_token_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Every 401 request heals at most once and a stale ``rejected_token`` never
    re-mints: with two probe attempts the flow mints exactly TWO generations and
    then terminates via the chained refresh error — no mint loop, v2-identical."""
    token_path = tmp_path / "dhan-token.json"
    _seed_token(token_path, "tok-1")
    guard = _dhan_env(monkeypatch, tmp_path, token_path=token_path)
    calls: list[tuple[str, str, dict[str, object]]] = []
    minted = iter(["tok-2", "tok-3"])

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        if "generateAccessToken" in url:
            return 200, {"status": "success", "data": {"accessToken": next(minted)}}
        return 401, {}

    broker = build_dhan_from_env(fetch=fetch, cooldown=guard)
    broker.connect()

    with pytest.raises(AuthenticationError):
        broker.verify_connection()
    # probe 1: tok-1 401 -> transport heals to tok-2; retry 401 -> probe refresh
    # reuses tok-2 (rejected tok-1 is stale, no mint) -> probe 2: tok-2 401 ->
    # transport heals to tok-3; retry 401 -> propagate. Exactly 2 mints, no loop.
    mint_urls = [url for _, url, _ in calls if "generateAccessToken" in url]
    assert len(mint_urls) == 2
    fund_calls = [call for call in calls if "/fundlimit" in call[1]]
    assert len(fund_calls) == 4  # 2 probes x (401 + retry)


def test_dhan_verify_connection_surfaces_cooldown_block_on_refresh(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When the TOTP window is active the refresh cannot mint — the typed
    TotpRateLimitError propagates, chained to the original DH-906 rejection."""
    _dhan_env(monkeypatch, tmp_path)
    real_guard = TotpCooldownGuard("dhan", cooldown_seconds=60.0, state_path=tmp_path / "cd.json")

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        if "generateAccessToken" in url:
            return 200, {"status": "success", "data": {"accessToken": "tok-1"}}
        return 400, {"errorMessage": "Invalid Token: DH-906"}

    broker = build_dhan_from_env(fetch=fetch, cooldown=real_guard)
    broker.connect()

    with pytest.raises(TotpRateLimitError) as excinfo:
        broker.verify_connection()
    assert isinstance(excinfo.value.__cause__, AuthenticationError)


def test_dhan_verify_connection_bypasses_read_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A verification probe must hit the wire — a cached 200 from before the
    token was revoked must not produce a false PASS."""
    token_path = tmp_path / "dhan-token.json"
    _seed_token(token_path, "tok-1")
    guard = _dhan_env(monkeypatch, tmp_path, token_path=token_path)
    state = {"fresh": True}
    calls: list[tuple[str, str, dict[str, object]]] = []
    minted = iter(["tok-2"])

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        if "generateAccessToken" in url:
            return 200, {"status": "success", "data": {"accessToken": next(minted)}}
        auth = str((kwargs.get("headers") or {}).get("access-token", ""))
        if auth == "tok-2":
            return 200, {"data": {"availabelBalance": 100.0}}
        if not state["fresh"]:
            return 400, {"errorMessage": "Invalid Token: DH-906"}
        return 200, {"data": {"availabelBalance": 100.0}}

    broker = build_dhan_from_env(fetch=fetch, cache_ttl_seconds=30.0, cooldown=guard)
    broker.connect()

    assert broker.get_account().balance.amount == 100  # caches the 200
    state["fresh"] = False  # token revoked server-side
    assert broker.verify_connection() is True  # wire probe + one refresh
    mint_urls = [url for _, url, _ in calls if "generateAccessToken" in url]
    assert len(mint_urls) == 1  # the refresh mint — the setup reuse never mints
    fund_calls = [call for call in calls if "/fundlimit" in call[1]]
    # setup (200, cached) + probe (400, wire) + retry (200, wire): the probe
    # bypassed the cached 200 and hit the wire.
    assert len(fund_calls) == 3
    assert fund_calls[-1][0] == "GET"  # last funds hit used the refreshed token


def test_dhan_verify_connection_requires_connected_broker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _dhan_env(monkeypatch, tmp_path)

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        return 200, {}

    broker = build_dhan_from_env(fetch=fetch)
    with pytest.raises(BrokerUnavailableError):
        broker.verify_connection()  # connect() not called


# ---------------------------------------------------------------------------
# Upstox verify_connection flow
# ---------------------------------------------------------------------------


def _upstox_fetch(
    *, reject_status: int = 401
) -> tuple[
    list[tuple[str, str, dict[str, object]]],
    object,
]:
    calls: list[tuple[str, str, dict[str, object]]] = []
    minted = iter(["utok-2"])

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        if "authorization/token" in url:
            return 200, {"access_token": next(minted), "expires_in": 86400}
        auth = str((kwargs.get("headers") or {}).get("Authorization", ""))
        if auth == "Bearer utok-2":
            return 200, {"data": {"available_to_trade": {"total": 100.0}}}
        return reject_status, {"errors": [{"code": "UDAPI100050", "message": "Invalid Token"}]}

    return calls, fetch


def _upstox_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    token_path: Path | None = None,
) -> TotpCooldownGuard:
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "")
    monkeypatch.setenv("UPSTOX_API_KEY", "api-key")
    monkeypatch.setenv("UPSTOX_API_SECRET", "api-secret")
    monkeypatch.setenv("UPSTOX_REDIRECT_URI", "http://127.0.0.1:18080/callback")
    monkeypatch.setenv("UPSTOX_REFRESH_TOKEN", "refresh-1")
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("UPSTOX_TOKEN_PATH", str(token_path or tmp_path / "upstox-token.json"))
    monkeypatch.delenv("UPSTOX_SANDBOX_TOKEN_PATH", raising=False)
    return TotpCooldownGuard("upstox", cooldown_seconds=0.0, state_path=tmp_path / "upstox-cd.json")


def test_upstox_verify_connection_refreshes_once_on_401(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token_path = tmp_path / "upstox-token.json"
    _seed_token(token_path, "utok-1", refresh_token="refresh-1")
    guard = _upstox_env(monkeypatch, tmp_path, token_path=token_path)
    calls, fetch = _upstox_fetch(reject_status=401)

    broker = build_upstox_from_env(fetch=fetch, cooldown=guard)
    broker.connect()

    assert broker.verify_connection() is True
    token_urls = [url for _, url, _ in calls if "authorization/token" in url]
    assert len(token_urls) == 1  # one refresh for the revoked token
    fund_calls = [call for call in calls if "get-funds-and-margin" in call[1]]
    assert len(fund_calls) == 2


def test_upstox_verify_connection_succeeds_with_static_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "static-secret")
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "LIVE")
    for name in (
        "UPSTOX_API_KEY",
        "UPSTOX_CLIENT_ID",
        "UPSTOX_API_SECRET",
        "UPSTOX_CLIENT_SECRET",
        "UPSTOX_REFRESH_TOKEN",
        "UPSTOX_TOKEN_PATH",
        "UPSTOX_SANDBOX_API_KEY",
        "UPSTOX_SANDBOX_API_SECRET",
        "UPSTOX_SANDBOX_REFRESH_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        return 200, {"data": {"available_to_trade": {"total": 100.0}}}

    broker = build_upstox_from_env(fetch=fetch)
    broker.connect()

    assert broker.verify_connection() is True
    assert any("get-funds-and-margin" in url for _, url, _ in calls)


def test_upstox_verify_connection_raises_on_non_token_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token_path = tmp_path / "upstox-token.json"
    _seed_token(token_path, "utok-1", refresh_token="refresh-1")
    _upstox_env(monkeypatch, tmp_path, token_path=token_path)
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        return 404, {"errors": [{"message": "not found"}]}

    broker = build_upstox_from_env(fetch=fetch)
    broker.connect()

    with pytest.raises(BrokerUnavailableError):
        broker.verify_connection()
    assert not any("authorization/token" in url for _, url, _ in calls)  # no refresh
