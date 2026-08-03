"""Contracts for v3 automatic authentication and read caching.

All tests use injected functions and deterministic clocks; no credentials or
network calls are used.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tradex_v3.domain import Equity
from tradex_v3.domain.errors import AuthenticationError, RateLimitError
from tradex_v3.infra.auth import dhan_totp_mint, upstox_refresh_mint
from tradex_v3.infra.cache import ReadCache
from tradex_v3.infra.provider_client import ProviderHttpClient
from tradex_v3.infra.token_lifecycle import DurableTokenManager, TokenMintResult
from tradex_v3.infra.totp_cooldown import TotpCooldownGuard
from tradex_v3.runtime.live import build_dhan_from_env, build_upstox_from_env


def test_durable_manager_reuses_valid_minted_token_until_refresh_buffer(tmp_path: Path) -> None:
    now = [100.0]
    minted = [0]

    def mint() -> TokenMintResult:
        minted[0] += 1
        return TokenMintResult(token=f"token-{minted[0]}", expires_at=200.0)

    manager = DurableTokenManager(
        tmp_path / "token.json",
        mint=mint,
        refresh_buffer_seconds=20.0,
        clock=lambda: now[0],
    )

    assert manager.ensure_token() == "token-1"
    assert manager.ensure_token() == "token-1"
    assert minted[0] == 1

    now[0] = 181.0
    assert manager.ensure_token() == "token-2"
    assert minted[0] == 2


def test_401_refresh_uses_injected_mint_once_and_persists(tmp_path: Path) -> None:
    minted: list[str] = []

    def mint() -> str:
        token = f"fresh-{len(minted) + 1}"
        minted.append(token)
        return token

    manager = DurableTokenManager(tmp_path / "token.json", mint=mint)
    assert manager.ensure_token() == "fresh-1"
    assert manager.ensure_token(rejected_token="fresh-1") == "fresh-2"
    assert manager.current() == "fresh-2"
    assert minted == ["fresh-1", "fresh-2"]


def test_stale_401_reuses_newer_durable_generation(tmp_path: Path) -> None:
    minted: list[str] = []

    def mint() -> str:
        token = f"token-{len(minted) + 1}"
        minted.append(token)
        return token

    first = DurableTokenManager(tmp_path / "token.json", mint=mint)
    assert first.ensure_token() == "token-1"
    assert first.ensure_token(rejected_token="token-1") == "token-2"

    second = DurableTokenManager(tmp_path / "token.json", mint=mint)
    assert second.ensure_token(rejected_token="token-1") == "token-2"
    assert minted == ["token-1", "token-2"]


# ---------------------------------------------------------------------------
# Token reuse: a freshly minted token with a past/short JWT exp must be reused
# between reads (Dhan sandbox TOTP mint returns tokens whose exp is already
# inside the refresh buffer; re-minting on every request is a mint loop).
# ---------------------------------------------------------------------------


def test_minted_token_with_past_expiry_is_reused_until_rejected(tmp_path: Path) -> None:
    minted = [0]

    def mint() -> TokenMintResult:
        minted[0] += 1
        return TokenMintResult(token=f"t{minted[0]}", expires_at=50.0)  # past at t=100

    manager = DurableTokenManager(
        tmp_path / "token.json", mint=mint, refresh_buffer_seconds=20.0, clock=lambda: 100.0
    )

    assert manager.ensure_token() == "t1"
    assert manager.ensure_token() == "t1"  # reuse, not a second mint
    assert manager.ensure_token() == "t1"
    assert minted[0] == 1


def test_minted_token_with_short_lifetime_within_buffer_is_reused(tmp_path: Path) -> None:
    minted = [0]

    def mint() -> TokenMintResult:
        minted[0] += 1
        # expires_at is inside the 20s refresh buffer at t=100.
        return TokenMintResult(token=f"s{minted[0]}", expires_at=110.0)

    manager = DurableTokenManager(
        tmp_path / "token.json", mint=mint, refresh_buffer_seconds=20.0, clock=lambda: 100.0
    )

    assert manager.ensure_token() == "s1"
    assert manager.ensure_token() == "s1"
    assert minted[0] == 1


def test_persisted_past_expiry_state_refreshes_once_then_reuses(tmp_path: Path) -> None:
    state_path = tmp_path / "token.json"
    state_path.write_text(
        json.dumps(
            {
                "generation": 1,
                "token": "old-token",
                "issued_at": "2026-01-01T00:00:00+00:00",
                "expires_at": 10.0,  # long past for a fresh manager
                "refresh_token": None,
            }
        )
    )
    minted: list[str] = []

    def mint() -> str:
        minted.append(f"fresh-{len(minted) + 1}")
        return minted[-1]

    manager = DurableTokenManager(state_path, mint=mint, clock=lambda: 100.0)

    assert manager.ensure_token() == "fresh-1"  # genuinely expired durable state → one mint
    assert manager.ensure_token() == "fresh-1"  # then reused
    assert minted == ["fresh-1"]


def test_v2_format_durable_state_is_reused(tmp_path: Path) -> None:
    """v2 (legacy) token-state files write ``access_token`` + ``expires_at_ms``.
    v3 must read those keys too so a valid durable LIVE token survives the
    migration instead of forcing a TOTP mint (G4 probe-before-mint)."""
    state_path = tmp_path / "v2-token.json"
    state_path.write_text(
        json.dumps(
            {
                "access_token": "v2-token",
                "expires_at": 9999999999.0,
                "expires_at_ms": int(9999999999.0 * 1000),
                "generation": 1,
                "issued_at": 1785652330.0,
                "source": "TOTP",
            }
        )
    )
    minted = [0]

    def mint() -> str:
        minted[0] += 1
        return f"fresh-{minted[0]}"

    manager = DurableTokenManager(state_path, mint=mint, clock=lambda: 200.0)

    assert manager.current() == "v2-token"  # the v2 ``access_token`` key is read
    assert manager.ensure_token() == "v2-token"  # probe-before-mint reuses it
    assert minted[0] == 0  # no mint while the v2 durable token is valid


def test_v2_format_expires_at_ms_fallback(tmp_path: Path) -> None:
    """A v2 file without ``expires_at`` (only ``expires_at_ms``) is still read."""
    state_path = tmp_path / "v2-token-ms.json"
    state_path.write_text(
        json.dumps(
            {
                "access_token": "v2-ms-token",
                "expires_at_ms": int(9999999999.0 * 1000),
                "generation": 3,
            }
        )
    )
    manager = DurableTokenManager(state_path, mint=lambda: "fresh", clock=lambda: 200.0)

    assert manager.current() == "v2-ms-token"
    assert manager.ensure_token() == "v2-ms-token"


def test_rejected_token_still_mints_new_generation_when_lifetime_clamped(
    tmp_path: Path,
) -> None:
    minted = [0]

    def mint() -> TokenMintResult:
        minted[0] += 1
        return TokenMintResult(token=f"tok-{minted[0]}", expires_at=50.0)  # past → clamped

    manager = DurableTokenManager(
        tmp_path / "token.json", mint=mint, refresh_buffer_seconds=20.0, clock=lambda: 100.0
    )

    assert manager.ensure_token() == "tok-1"
    assert manager.ensure_token(rejected_token="tok-1") == "tok-2"  # 401-once still mints
    assert minted[0] == 2


# ---------------------------------------------------------------------------
# Rate-limit hardening: a rate-limit mint rejection (any phrasing) must raise
# the typed RateLimitError — never be masked as a generic AuthenticationError
# or the misleading "missing accessToken" (Dhan returns HTTP 200 + status:error
# for TOTP rate limits). A plain credential rejection stays AuthenticationError.
# ---------------------------------------------------------------------------


def _dhan_mint(message: str, *, status: int = 200) -> RateLimitError | AuthenticationError:
    """Run a Dhan TOTP mint against a fake fetch that returns a rejection body."""

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        return status, {"status": "error", "message": message}

    mint = dhan_totp_mint(fetch=fetch, client_id="c", pin="1234", totp_secret="JBSWY3DPEHPK3PXP")
    try:
        mint()
    except (RateLimitError, AuthenticationError) as exc:
        return exc
    raise AssertionError(f"mint unexpectedly succeeded for {message!r}")


@pytest.mark.parametrize(
    "message",
    [
        "Token can be generated only once every 2 minutes",
        "Rate limit exceeded. Please try again later.",
        "Too many attempts. Please try after some time.",
        "Token generation is throttled. Retry in 2 minutes.",
        "ONCE EVERY 2 MINUTES",
        "cooldown active, try again after some time",
    ],
)
def test_dhan_totp_mint_raises_rate_limit_error_for_variants(message: str) -> None:
    exc = _dhan_mint(message)
    assert isinstance(exc, RateLimitError)
    assert not isinstance(exc, AuthenticationError)


def test_dhan_totp_mint_429_raises_rate_limit_error() -> None:
    exc = _dhan_mint("rate limit", status=429)
    assert isinstance(exc, RateLimitError)


def test_dhan_totp_mint_plain_rejection_stays_authentication_error() -> None:
    exc = _dhan_mint("Invalid PIN, please try again")
    assert isinstance(exc, AuthenticationError)
    assert not isinstance(exc, RateLimitError)


def _dhan_mint_camel(message: str, *, status: int = 200) -> RateLimitError | AuthenticationError:
    """Run a Dhan TOTP mint against a rejection body using Dhan's camelCase
    ``errorMessage`` key (the real generateAccessToken / funds error shape)."""

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        return status, {"status": "error", "errorMessage": message}

    mint = dhan_totp_mint(fetch=fetch, client_id="c", pin="1234", totp_secret="JBSWY3DPEHPK3PXP")
    try:
        mint()
    except (RateLimitError, AuthenticationError) as exc:
        return exc
    raise AssertionError(f"mint unexpectedly succeeded for {message!r}")


@pytest.mark.parametrize(
    "message",
    [
        "Token can be generated only once every 2 minutes",
        "Rate limit exceeded. Please try again later.",
        "Too many attempts. Please try after some time.",
    ],
)
def test_dhan_totp_mint_camelcase_rate_limit_is_typed(message: str) -> None:
    """A camelCase ``errorMessage`` rate-limit rejection must raise the typed
    RateLimitError — never degrade to the generic "missing accessToken" which
    hides the cooldown (Dhan returns HTTP 200 + status:error for these)."""
    exc = _dhan_mint_camel(message)
    assert isinstance(exc, RateLimitError)
    assert not isinstance(exc, AuthenticationError)


def test_dhan_totp_mint_camelcase_invalid_totp_surfaces_reason() -> None:
    """A camelCase ``errorMessage`` credential rejection must preserve the
    server reason ("Invalid TOTP") instead of the misleading generic error."""
    exc = _dhan_mint_camel("Invalid TOTP")
    assert isinstance(exc, AuthenticationError)
    assert not isinstance(exc, RateLimitError)
    assert "Invalid TOTP" in str(exc)
    assert "missing accessToken" not in str(exc)


def _upstox_mint(message: str, *, status: int = 429) -> RateLimitError | AuthenticationError:
    """Run an Upstox refresh mint against a fake fetch returning a rejection."""

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        return status, {"error": message, "error_description": message}

    mint = upstox_refresh_mint(
        fetch=fetch,
        client_id="c",
        client_secret="s",
        redirect_uri="http://127.0.0.1:18080/callback",
        refresh_token="r",
    )
    try:
        mint()
    except (RateLimitError, AuthenticationError) as exc:
        return exc
    raise AssertionError(f"mint unexpectedly succeeded for {message!r}")


@pytest.mark.parametrize(
    "message",
    [
        "UDAPI100500 - Maximum number of OTP generation attempts exceeded",
        "Too many requests. Please try again later.",
        "Rate limit exceeded",
        "throttled, retry in 10 min",
    ],
)
def test_upstox_refresh_mint_raises_rate_limit_error_for_variants(message: str) -> None:
    exc = _upstox_mint(message)
    assert isinstance(exc, RateLimitError)
    assert not isinstance(exc, AuthenticationError)


def test_upstox_refresh_mint_plain_rejection_stays_authentication_error() -> None:
    exc = _upstox_mint("invalid_client", status=400)
    assert isinstance(exc, AuthenticationError)
    assert not isinstance(exc, RateLimitError)


def test_read_cache_hits_until_ttl_then_expires() -> None:
    now = [10.0]
    cache = ReadCache(clock=lambda: now[0])

    assert cache.get("quote") is None
    cache.set("quote", {"ltp": 100}, ttl_seconds=5.0)
    assert cache.get("quote") == {"ltp": 100}
    now[0] = 15.1
    assert cache.get("quote") is None
    assert cache.expired_count == 1


def test_provider_client_caches_reads_but_never_writes() -> None:
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(method)
        return 200, {"calls": len(calls)}

    client = ProviderHttpClient(
        fetch=fetch,
        cache_ttl_seconds=60.0,
        retry_base_delay=0.0,
        retry_jitter=0.0,
    )

    assert client.get("/quote") == (200, {"calls": 1})
    assert client.get("/quote") == (200, {"calls": 1})
    assert client.post("/orders", json={"quantity": 1}) == (200, {"calls": 2})
    assert client.post("/orders", json={"quantity": 1}) == (200, {"calls": 3})
    assert calls == ["GET", "POST", "POST"]


def test_provider_client_can_cache_provider_read_post_explicitly() -> None:
    calls: list[int] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(1)
        return 200, {"value": len(calls)}

    client = ProviderHttpClient(fetch=fetch, cache_ttl_seconds=30.0)

    assert client.request("POST", "/marketfeed/quote", cache_read=True) == (
        200,
        {"value": 1},
    )
    assert client.request("POST", "/marketfeed/quote", cache_read=True) == (
        200,
        {"value": 1},
    )
    assert calls == [1]


def test_provider_client_never_caches_explicit_false_even_for_get() -> None:
    """``cache_read=False`` must override the safe-method (GET) default so
    mutable order state is never served from the read cache."""
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(url)
        return 200, {"order_id": len(calls)}

    client = ProviderHttpClient(fetch=fetch, cache_ttl_seconds=60.0)

    assert client.get("/orders/1", cache_read=False) == (200, {"order_id": 1})
    assert client.get("/orders/1", cache_read=False) == (200, {"order_id": 2})
    assert calls == ["/orders/1", "/orders/1"]  # every lookup hits the provider


# ---------------------------------------------------------------------------
# Factory-level wiring: Dhan TOTP and Upstox refresh managers + cache TTL
# ---------------------------------------------------------------------------


def _dhan_fetch(tokens: list[str]) -> tuple[list[tuple[str, str, dict[str, Any]]], Any]:
    calls: list[tuple[str, str, dict[str, Any]]] = []
    minted = iter(tokens)

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        if "generateAccessToken" in url:
            return 200, {"status": "success", "data": {"accessToken": next(minted)}}
        auth = str((kwargs.get("headers") or {}).get("access-token", ""))
        if auth == tokens[-1]:
            return 200, {
                "data": {"NSE_EQ": {"2885": {"last_price": 100, "volume": 1, "depth": {}}}}
            }
        return 401, {}

    return calls, fetch


def test_dhan_factory_wires_totp_manager_and_refreshes_on_401(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_PIN", "1234")
    monkeypatch.setenv("DHAN_TOTP_SECRET", "JBSWY3DPEHPK3PXP")
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    # Hermetic: pin the token state to tmp and disable the cooldown window so
    # the mint + 401-refresh sequence can run back-to-back (the factory default
    # is a durable path + a real 120s Dhan guard; both are covered elsewhere).
    monkeypatch.setenv("DHAN_TOKEN_PATH", str(tmp_path / "dhan-token.json"))
    monkeypatch.delenv("DHAN_REFRESH_BUFFER_MINUTES", raising=False)
    cooldown = TotpCooldownGuard("dhan", cooldown_seconds=0.0, state_path=tmp_path / "dhan-cd.json")
    calls, fetch = _dhan_fetch(["totp-1", "totp-2"])

    broker = build_dhan_from_env(fetch=fetch, cooldown=cooldown)
    instrument = Equity.of("NSE", "RELIANCE")
    broker.registry.register(instrument.instrument_id, {"key": "2885"})
    broker.connect()

    quote = broker.get_quote(instrument)

    assert quote.ltp.value == 100
    mint_urls = [url for _, url, _ in calls if "generateAccessToken" in url]
    assert len(mint_urls) == 2  # initial mint + 401 refresh
    auths = [str((kwargs.get("headers") or {}).get("access-token", "")) for _, _, kwargs in calls]
    assert "totp-2" in auths  # retried request used the refreshed token


def test_upstox_factory_wires_refresh_manager_on_401(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "")
    monkeypatch.setenv("UPSTOX_API_KEY", "api-key")
    monkeypatch.setenv("UPSTOX_API_SECRET", "api-secret")
    monkeypatch.setenv("UPSTOX_REDIRECT_URI", "http://127.0.0.1:18080/callback")
    monkeypatch.setenv("UPSTOX_REFRESH_TOKEN", "refresh-1")
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "LIVE")
    # Hermetic: pin the token state to tmp and disable the cooldown window so
    # the mint + 401-refresh sequence can run back-to-back.
    monkeypatch.setenv("UPSTOX_TOKEN_PATH", str(tmp_path / "upstox-token.json"))
    monkeypatch.delenv("UPSTOX_SANDBOX_TOKEN_PATH", raising=False)
    cooldown = TotpCooldownGuard(
        "upstox", cooldown_seconds=0.0, state_path=tmp_path / "upstox-cd.json"
    )
    calls: list[tuple[str, str, dict[str, Any]]] = []
    minted = iter(["tok-1", "tok-2"])

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        if "authorization/token" in url:
            return 200, {
                "access_token": next(minted),
                "refresh_token": "refresh-2",
                "expires_in": 86400,
            }
        auth = str((kwargs.get("headers") or {}).get("Authorization", ""))
        if auth == "Bearer tok-2":
            return 200, {"data": {"NSE_EQ|INE002A01018": {"last_price": 200, "depth": {}}}}
        return 401, {}

    broker = build_upstox_from_env(fetch=fetch, cooldown=cooldown)
    instrument = Equity.of("NSE", "RELIANCE")
    broker.registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    broker.connect()

    quote = broker.get_quote(instrument)

    assert quote.ltp.value == 200
    token_urls = [url for _, url, _ in calls if "authorization/token" in url]
    assert len(token_urls) == 2  # initial mint + 401 refresh


def test_factory_cache_ttl_serves_second_quote_from_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "dhan-secret")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    # Hermetic: the static-token path must be exercised, not a TOTP mint.
    monkeypatch.delenv("DHAN_PIN", raising=False)
    monkeypatch.delenv("DHAN_TOTP_SECRET", raising=False)
    monkeypatch.delenv("DHAN_TOKEN_PATH", raising=False)
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(url)
        return 200, {"data": {"NSE_EQ": {"2885": {"last_price": 100, "volume": 1, "depth": {}}}}}

    broker = build_dhan_from_env(fetch=fetch, cache_ttl_seconds=30.0)
    instrument = Equity.of("NSE", "RELIANCE")
    broker.registry.register(instrument.instrument_id, {"key": "2885"})
    broker.connect()

    q1 = broker.get_quote(instrument)
    q2 = broker.get_quote(instrument)

    assert q1.ltp.value == 100
    assert q2.ltp.value == 100
    assert len(calls) == 1  # second read served from cache
