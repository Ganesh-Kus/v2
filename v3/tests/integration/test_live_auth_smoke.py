"""Credential-gated, read-only live smoke tests for v3 auth (D-22).

These tests exercise the authentication path end-to-end against the
Dhan/Upstox **SANDBOX** environments:

* Dhan: the env factory builds a ``DurableTokenManager`` wired to the TOTP mint
  (``DHAN_PIN`` + ``DHAN_TOTP_SECRET``) and a fresh access token is minted via
  ``auth.dhan.co/app/generateAccessToken`` before any read.
* Upstox: the env factory is used with a **static dashboard-generated access
  token** (``UPSTOX_SANDBOX_ACCESS_TOKEN``). Upstox has no ``refresh_token``
  grant (the token endpoint rejects ``grant_type=refresh_token`` with
  ``UDAPI1016 "Code is required"``) and does not return refresh tokens from
  TOTP minting; sandbox access tokens are issued from the Upstox developer
  dashboard "Generate" button with ~30-day validity.

Live HTTP goes through ``resolve_fetch``, which prefers the optional
``curl-cffi`` browser-impersonating client — ``api.upstox.com`` bans plain
stdlib urllib with Cloudflare ``error code: 1010``.

Every request in the smoke is read-only: search, quote, LTP, depth, history,
positions, holdings, account, portfolio. No order/cancel/modify/extension/eDIS
or WebSocket call is made, and the live-order gate is asserted to block writes
on the same broker instance. Output is sanitized — only operation names, result
types/counts, and exception class names; never tokens or response bodies.

The tests SKIP unless ``TRADEX_LIVE_SMOKE=1`` and the sandbox credentials are
present. They are opt-in by design so the normal suite never touches the network;
instrument mappings are loaded internally from each provider master.

Run (from ``v3/``)::

    TRADEX_LIVE_SMOKE=1 DHAN_ENVIRONMENT=SANDBOX \\
      DHAN_SANDBOX_CLIENT_ID=... DHAN_PIN=... DHAN_TOTP_SECRET=... \\
      PYTHONPATH=src python -m pytest tests/integration/test_live_auth_smoke.py -v -s

    TRADEX_LIVE_SMOKE=1 UPSTOX_ENVIRONMENT=SANDBOX \\
      UPSTOX_SANDBOX_ACCESS_TOKEN=... \\
      PYTHONPATH=src python -m pytest tests/integration/test_live_auth_smoke.py -v -s

The 401-once refresh and durable-state persistence are covered offline by
``tests/contracts/test_auth_cache.py``; this smoke only proves the real provider
accepts the token.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from tradex_v3.domain import (
    Equity,
    OrderRequest,
    OrderSide,
    OrderType,
    Price,
    Quantity,
    Timeframe,
)
from tradex_v3.domain.errors import OrderRejectedError
from tradex_v3.runtime.live import (
    build_dhan_from_env,
    build_upstox_from_env,
    resolve_fetch,
)

_OPT_IN = "TRADEX_LIVE_SMOKE"
JsonFetch = Callable[..., tuple[int, Any]]
# Operations that actually require an authenticated provider call. ``search`` is
# a local universe filter and must never count toward the auth-success assertion.
_NETWORK_READS = frozenset(
    {"quote", "ltp", "depth", "history", "positions", "holdings", "account", "portfolio"}
)


def _require(*required: str) -> None:
    """Skip unless the operator opted in AND supplied the sandbox credentials."""
    if os.environ.get(_OPT_IN) != "1":
        pytest.skip("set TRADEX_LIVE_SMOKE=1 to run the credentialed live smoke")
    missing = [name for name in required if not os.environ.get(name, "").strip()]
    if missing:
        pytest.skip(f"missing sandbox credentials: {', '.join(sorted(missing))}")


def _counting_fetch(timeout: float = 20.0) -> tuple[list[str], JsonFetch]:
    """Wrap the real live fetch (curl_cffi when installed), recording URLs."""
    real = resolve_fetch(timeout=timeout)
    urls: list[str] = []

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, Any]:
        urls.append(url)
        return real(method, url, **kwargs)

    return urls, fetch


def _record(results: list[dict[str, object]], operation: str, action: Callable[[], object]) -> None:
    try:
        value = action()
    except Exception as exc:  # noqa: BLE001 — record the class name only
        results.append({"operation": operation, "ok": False, "error": type(exc).__name__})
        return
    if isinstance(value, list):
        detail: dict[str, object] = {"count": len(value)}
    elif hasattr(value, "candles"):
        detail = {"type": type(value).__name__, "count": len(value.candles)}
    elif hasattr(value, "pairs"):
        detail = {"type": type(value).__name__, "count": len(value.pairs)}
    else:
        detail = {"type": type(value).__name__}
    results.append({"operation": operation, "ok": True, **detail})


def _order_request() -> OrderRequest:
    return OrderRequest(
        instrument=Equity.of("NSE", "RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal(1)),
        price=Price(value=Decimal(100)),
    )


@pytest.mark.live
def test_dhan_sandbox_auto_auth_mint_and_read_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dhan TOTP mint fires and at least one read authenticates against sandbox."""
    _require(
        "DHAN_SANDBOX_CLIENT_ID",
        "DHAN_PIN",
        "DHAN_TOTP_SECRET",
    )
    # Force sandbox and an in-memory token manager (no durable file clobbering).
    monkeypatch.setenv("DHAN_ENVIRONMENT", "SANDBOX")
    monkeypatch.setenv("DHAN_REFRESH_BUFFER_MINUTES", "10")
    monkeypatch.delenv("DHAN_TOKEN_PATH", raising=False)
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("DHAN_SANDBOX_ACCESS_TOKEN", raising=False)

    urls, fetch = _counting_fetch()
    broker = build_dhan_from_env(
        fetch=fetch, allow_order_operations=False, load_instruments=True
    )
    instrument = Equity.of("NSE", "RELIANCE")
    broker.connect()
    results: list[dict[str, object]] = []
    try:
        now = datetime.now(UTC)
        _record(results, "search", lambda: broker.search("RELIANCE"))
        _record(results, "quote", lambda: broker.get_quote(instrument))
        _record(results, "ltp", lambda: broker.ltp(instrument))
        _record(results, "depth", lambda: broker.depth(instrument))
        _record(
            results,
            "history",
            lambda: broker.history(instrument, Timeframe.D1, now - timedelta(days=7), now),
        )
        _record(results, "positions", broker.get_positions)
        _record(results, "holdings", broker.get_holdings)
        _record(results, "account", broker.get_account)
        _record(results, "portfolio", broker.get_portfolio)
        with pytest.raises(OrderRejectedError, match="live order gate"):
            broker.submit_order(_order_request())
    finally:
        broker.close()

    mint_urls = [url for url in urls if "generateAccessToken" in url]
    print(
        json.dumps(
            {
                "provider": "dhan",
                "read_only": True,
                "mint_calls": len(mint_urls),
                "results": results,
            },
            indent=2,
        )
    )
    assert mint_urls, "Dhan auto-auth TOTP mint never fired against sandbox"
    assert any(row["ok"] for row in results if row["operation"] in _NETWORK_READS), (
        f"no authenticated Dhan read succeeded: {results}"
    )


@pytest.mark.live
def test_upstox_sandbox_static_token_and_read_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dashboard-generated sandbox access token authenticates read-only calls."""
    _require(
        "UPSTOX_SANDBOX_ACCESS_TOKEN",
    )
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "SANDBOX")
    for name in (
        "UPSTOX_TOKEN_PATH",
        "UPSTOX_SANDBOX_TOKEN_PATH",
        "UPSTOX_ACCESS_TOKEN",
        "UPSTOX_REFRESH_TOKEN",
        "UPSTOX_SANDBOX_REFRESH_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)

    urls, fetch = _counting_fetch()
    broker = build_upstox_from_env(
        fetch=fetch, allow_order_operations=False, load_instruments=True
    )
    instrument = Equity.of("NSE", "RELIANCE")
    broker.connect()
    results: list[dict[str, object]] = []
    try:
        now = datetime.now(UTC)
        _record(results, "search", lambda: broker.search("RELIANCE"))
        _record(results, "quote", lambda: broker.get_quote(instrument))
        _record(results, "ltp", lambda: broker.ltp(instrument))
        _record(results, "depth", lambda: broker.depth(instrument))
        _record(
            results,
            "history",
            lambda: broker.history(instrument, Timeframe.D1, now - timedelta(days=7), now),
        )
        _record(results, "positions", broker.get_positions)
        _record(results, "holdings", broker.get_holdings)
        _record(results, "account", broker.get_account)
        _record(results, "portfolio", broker.get_portfolio)
        with pytest.raises(OrderRejectedError, match="live order gate"):
            broker.submit_order(_order_request())
    finally:
        broker.close()

    token_calls = [url for url in urls if "authorization/token" in url]
    print(
        json.dumps(
            {
                "provider": "upstox",
                "read_only": True,
                "auth_mode": "static-dashboard-token",
                "token_endpoint_calls": len(token_calls),
                "results": results,
            },
            indent=2,
        )
    )
    assert not token_calls, "static-token mode must never call the token endpoint"
    assert any(row["ok"] for row in results if row["operation"] in _NETWORK_READS), (
        f"no authenticated Upstox read succeeded: {results}"
    )
