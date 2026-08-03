"""Credential-gated live broker construction (F19/F20, N7/N9).

This module is the only v3 boundary that turns environment credentials into a
real provider HTTP fetch. It uses stdlib urllib, keeps secrets in memory only,
and never enables live order placement; the runtime risk gate controls that
separately. Tests inject ``fetch`` and never contact the network.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
import re
import shlex
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.brokers.upstox import UpstoxBroker
from tradex_v3.domain.errors import AuthenticationError, SDKError
from tradex_v3.infra.auth import dhan_totp_mint, upstox_refresh_mint
from tradex_v3.infra.paths import default_token_state_path
from tradex_v3.infra.token_lifecycle import DurableTokenManager, TokenLifecyclePort
from tradex_v3.infra.totp_cooldown import TotpCooldownGuard
from tradex_v3.infra.transport import Fetch

JsonFetch = Callable[..., tuple[int, Any]]

_DHAN_INSTRUMENT_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
_UPSTOX_INSTRUMENT_MASTER_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
)


def load_env_file(path: str | Path, *, override: bool = False) -> tuple[str, ...]:
    """Load simple ``KEY=VALUE`` entries into this process only.

    This deliberately does not write files, expand variables, or print values.
    It is an explicit opt-in helper for local smoke commands; ``runtime.boot``
    never discovers or loads credential files implicitly. Existing environment
    values win unless ``override=True`` is requested by the caller.
    """
    loaded: list[str] = []
    for number, raw_line in enumerate(Path(path).read_text().splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise SDKError(f"invalid environment entry at line {number}")
        name, raw_value = (part.strip() for part in line.split("=", 1))
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None:
            raise SDKError(f"invalid environment variable at line {number}")
        value = raw_value
        if raw_value[:1] in {"'", '"'}:
            try:
                parts = shlex.split(raw_value, comments=False, posix=True)
            except ValueError as exc:
                raise SDKError(f"invalid quoted environment value at line {number}") from exc
            if len(parts) != 1:
                raise SDKError(f"invalid environment value at line {number}")
            value = parts[0]
        if override or name not in os.environ:
            os.environ[name] = value
        loaded.append(name)
    return tuple(loaded)


def _env(name: str, *, required: bool = True) -> str:
    value = os.environ.get(name, "").strip()
    if required and not value:
        raise AuthenticationError(f"missing live credential: {name}")
    return value


def provider_environment(provider: str) -> str:
    """Return the configured provider environment without exposing credentials."""
    return os.environ.get(f"{provider}_ENVIRONMENT", "LIVE").strip().upper()


# Internal alias retained so factory code reads naturally.
_environment = provider_environment


def _urllib_fetch(timeout: float = 30.0) -> Fetch:
    """Create a JSON HTTP fetch callable; response bodies are decoded only.

    This stdlib fallback is Cloudflare-blocked by ``api.upstox.com`` (error
    1010) because plain urllib lacks a real browser TLS fingerprint; the
    curl_cffi fetch below is preferred whenever it is installed.
    """

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        headers = {str(k): str(v) for k, v in dict(kwargs.pop("headers", {})).items()}
        params = kwargs.pop("params", None)
        payload = kwargs.pop("json", None)
        raw_data = kwargs.pop("data", None)
        raw_response = bool(kwargs.pop("raw_response", False))
        if params:
            query = urlencode({str(k): str(v) for k, v in dict(params).items()})
            url = f"{url}{'&' if '?' in url else '?'}{query}"
        data: bytes | None = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        elif raw_data is not None:
            # Form-encoded bodies (OAuth/token endpoints) are passed as ``data``.
            data = raw_data if isinstance(raw_data, bytes) else str(raw_data).encode("utf-8")
        request = Request(url, data=data, headers=headers, method=method.upper())
        try:
            with urlopen(request, timeout=timeout) as response:  # noqa: S310 — configured broker URL
                raw = response.read()
                body: object = (
                    raw
                    if raw_response
                    else (json.loads(raw.decode("utf-8")) if raw else {})
                )
                return int(response.status), body
        except Exception as exc:  # noqa: BLE001 — preserve status when available
            status = getattr(exc, "code", None)
            if isinstance(status, int):
                raw = exc.read() if hasattr(exc, "read") else b""
                if raw_response:
                    return status, raw
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                except (UnicodeDecodeError, json.JSONDecodeError):
                    body = {"error": "provider request failed"}
                return status, body
            raise SDKError("live provider request failed") from exc

    return fetch


def _curl_cffi_available() -> bool:
    """True when the optional ``curl-cffi`` dependency is importable."""
    try:
        import curl_cffi  # noqa: F401, PLC0415 — optional dependency
    except ImportError:
        return False
    return True


def _curl_cffi_fetch(timeout: float = 30.0) -> Fetch:
    """JSON fetch that impersonates a real Chrome TLS fingerprint (Cloudflare fix).

    ``api.upstox.com`` bans plain urllib with Cloudflare ``error code: 1010``;
    impersonating a browser signature passes the check. Form-encoded bodies
    (OAuth/token endpoints) arrive as ``data``; JSON payloads as ``json``.
    """
    from curl_cffi import requests as cffi_requests  # noqa: PLC0415

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        headers = {str(k): str(v) for k, v in dict(kwargs.pop("headers", {})).items()}
        params = kwargs.pop("params", None)
        payload = kwargs.pop("json", None)
        raw_data = kwargs.pop("data", None)
        raw_response = bool(kwargs.pop("raw_response", False))
        try:
            response = cffi_requests.request(
                method.upper(),
                url,
                headers=headers or None,
                params=params,
                json=payload,
                data=raw_data,
                impersonate="chrome131",
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001 — surface as SDKError, never leak
            raise SDKError("live provider request failed") from exc
        if raw_response:
            body: object = response.content
        else:
            try:
                body = response.json()
            except ValueError:
                body = {}
        return int(response.status_code), body

    return fetch


def _dhan_master_loader(
    fetch: Fetch,
    *,
    strict: bool,
) -> Callable[[], list[dict[str, Any]]]:
    def load() -> list[dict[str, Any]]:
        try:
            status, body = fetch("GET", _DHAN_INSTRUMENT_MASTER_URL, raw_response=True)
        except Exception:
            if strict:
                raise
            return []
        if status < 200 or status >= 300:
            if strict:
                raise SDKError(f"Dhan instrument master request failed: HTTP {status}")
            return []
        if isinstance(body, bytes):
            text = body.decode("utf-8-sig")
        elif isinstance(body, str):
            text = body
        elif isinstance(body, list):
            return [dict(row) for row in body if isinstance(row, dict)]
        elif isinstance(body, dict) and isinstance(body.get("rows"), list):
            return [dict(row) for row in body["rows"] if isinstance(row, dict)]
        else:
            if strict:
                raise SDKError("Dhan instrument master response was not CSV data")
            return []
        rows = [dict(row) for row in csv.DictReader(io.StringIO(text))]
        if strict and not rows:
            raise SDKError("Dhan instrument master response contained no rows")
        return rows

    return load


def _upstox_master_loader(
    fetch: Fetch,
    *,
    strict: bool,
) -> Callable[[], list[dict[str, Any]]]:
    def load() -> list[dict[str, Any]]:
        try:
            status, body = fetch("GET", _UPSTOX_INSTRUMENT_MASTER_URL, raw_response=True)
        except Exception:
            if strict:
                raise
            return []
        if status < 200 or status >= 300:
            if strict:
                raise SDKError(f"Upstox instrument master request failed: HTTP {status}")
            return []
        if isinstance(body, bytes):
            try:
                decoded = gzip.decompress(body)
            except OSError:
                decoded = body
            parsed: object = json.loads(decoded.decode("utf-8"))
        elif isinstance(body, str):
            parsed = json.loads(body)
        elif isinstance(body, list):
            parsed = body
        elif isinstance(body, dict) and isinstance(body.get("rows"), list):
            parsed = body["rows"]
        else:
            if strict:
                raise SDKError("Upstox instrument master response was not JSON data")
            return []
        if not isinstance(parsed, list):
            raise SDKError("Upstox instrument master must be a JSON array")
        rows = [dict(row) for row in parsed if isinstance(row, dict)]
        if strict and not rows:
            raise SDKError("Upstox instrument master response contained no rows")
        return rows

    return load


def resolve_fetch(timeout: float = 30.0) -> Fetch:
    """Return a live fetch, preferring curl_cffi (browser impersonation) when the
    optional dependency is installed and falling back to stdlib urllib."""
    if _curl_cffi_available():
        return _curl_cffi_fetch(timeout)
    return _urllib_fetch(timeout)


def _dhan_base(environment: str) -> str:
    if environment == "SANDBOX":
        return os.environ.get("DHAN_SANDBOX_REST_BASE_URL", "https://sandbox.dhan.co/v2").rstrip(
            "/"
        )
    return os.environ.get("DHAN_REST_BASE_URL", "https://api.dhan.co/v2").rstrip("/")


def _upstox_bases(environment: str) -> tuple[str, str, str]:
    prefix = "UPSTOX_SANDBOX_" if environment == "SANDBOX" else "UPSTOX_"
    return (
        os.environ.get(f"{prefix}BASE_URL", "https://api.upstox.com/v2").rstrip("/"),
        os.environ.get(f"{prefix}BASE_HFT", "https://api-hft.upstox.com/v3").rstrip("/"),
        os.environ.get(f"{prefix}BASE_V3", "https://api.upstox.com/v3").rstrip("/"),
    )


def _dhan_token_manager(
    fetch: Fetch,
    client_id: str,
    *,
    cooldown: TotpCooldownGuard | None = None,
) -> TokenLifecyclePort | None:
    """Build a durable Dhan TOTP manager when PIN+TOTP credentials are present.

    Defaults ``DHAN_TOKEN_PATH`` to a durable ``runtime/dhan-token-state.json``
    (G4) so probe-before-mint reuses a valid token across restarts, and wires a
    real 120s cooldown guard (G3) unless the caller injects one (tests).
    """
    pin = os.environ.get("DHAN_PIN", "").strip()
    totp_secret = os.environ.get("DHAN_TOTP_SECRET", "").strip()
    if not (client_id and pin and totp_secret):
        return None
    try:
        buffer_minutes = float(os.environ.get("DHAN_REFRESH_BUFFER_MINUTES", "10"))
    except ValueError:
        buffer_minutes = 10.0
    return DurableTokenManager(
        os.environ.get("DHAN_TOKEN_PATH") or str(default_token_state_path("dhan")),
        mint=dhan_totp_mint(
            fetch=fetch,
            client_id=client_id,
            pin=pin,
            totp_secret=totp_secret,
        ),
        refresh_buffer_seconds=buffer_minutes * 60.0,
        clock=time.time,  # expires_at from the mint is epoch-based (JWT exp)
        cooldown=cooldown or TotpCooldownGuard.for_broker("dhan"),
    )


def _upstox_token_manager(
    fetch: Fetch,
    environment: str,
    *,
    cooldown: TotpCooldownGuard | None = None,
) -> TokenLifecyclePort | None:
    """Build a durable Upstox refresh manager when client creds + refresh token exist.

    Defaults the token path to durable ``runtime/upstox-token-state.json`` (G4)
    and wires a 600s cooldown guard (G3) unless a guard is injected.
    """
    prefix = "UPSTOX_SANDBOX_" if environment == "SANDBOX" else "UPSTOX_"
    client_id = (
        os.environ.get(f"{prefix}API_KEY") or os.environ.get(f"{prefix}CLIENT_ID") or ""
    ).strip()
    client_secret = (
        os.environ.get(f"{prefix}API_SECRET") or os.environ.get(f"{prefix}CLIENT_SECRET") or ""
    ).strip()
    redirect_uri = os.environ.get(
        f"{prefix}REDIRECT_URI", "http://127.0.0.1:18080/callback"
    ).strip()
    env_refresh = os.environ.get(f"{prefix}REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and env_refresh):
        return None

    def build(refresh: str) -> DurableTokenManager:
        return DurableTokenManager(
            os.environ.get(f"{prefix}TOKEN_PATH") or str(default_token_state_path("upstox")),
            mint=upstox_refresh_mint(
                fetch=fetch,
                client_id=client_id,
                client_secret=client_secret,
                redirect_uri=redirect_uri,
                refresh_token=refresh,
            ),
            refresh_buffer_seconds=1800.0,
            clock=time.time,  # expires_at from the mint is epoch-based (now + expires_in)
            cooldown=cooldown or TotpCooldownGuard.for_broker("upstox"),
        )

    manager = build(env_refresh)
    # Prefer a rotated refresh token already persisted in durable state.
    persisted = manager.persisted_refresh_token()
    return build(persisted) if persisted else manager


def build_dhan_from_env(
    *,
    fetch: JsonFetch | None = None,
    registry: InstrumentRegistry | None = None,
    expected_environment: str | None = None,
    allow_order_operations: bool = False,
    timeout: float = 30.0,
    cache_ttl_seconds: float = 0.0,
    cooldown: TotpCooldownGuard | None = None,
    load_instruments: bool | None = None,
) -> DhanBroker:
    """Build a Dhan broker from env credentials; no network call occurs yet."""
    environment = _environment("DHAN")
    if environment not in {"LIVE", "SANDBOX"}:
        raise SDKError(f"unsupported DHAN_ENVIRONMENT: {environment!r}")
    if expected_environment is not None and environment != expected_environment.strip().upper():
        raise SDKError(
            f"DHAN_ENVIRONMENT {environment!r} does not match runtime "
            f"environment {expected_environment!r}"
        )
    client_id = (
        _env("DHAN_SANDBOX_CLIENT_ID") if environment == "SANDBOX" else _env("DHAN_CLIENT_ID")
    )
    resolved_fetch = fetch or resolve_fetch(timeout)
    token_manager = _dhan_token_manager(resolved_fetch, client_id, cooldown=cooldown)
    should_load_instruments = fetch is None if load_instruments is None else load_instruments
    instrument_loader = (
        _dhan_master_loader(resolved_fetch, strict=fetch is None)
        if should_load_instruments
        else None
    )
    # A static token is only required when no TOTP manager can mint on demand.
    token = ""
    if token_manager is None:
        token = (
            _env("DHAN_SANDBOX_ACCESS_TOKEN")
            if environment == "SANDBOX"
            else _env("DHAN_ACCESS_TOKEN")
        )
    return DhanBroker.from_fetch(
        fetch=resolved_fetch,
        registry=registry,
        client_id=client_id,
        access_token=token,
        token_manager=token_manager,
        base_url=_dhan_base(environment),
        allow_order_operations=allow_order_operations,
        instrument_loader=instrument_loader,
        cache_ttl_seconds=cache_ttl_seconds,
    )


def build_upstox_from_env(
    *,
    fetch: JsonFetch | None = None,
    registry: InstrumentRegistry | None = None,
    expected_environment: str | None = None,
    allow_order_operations: bool = False,
    timeout: float = 30.0,
    cache_ttl_seconds: float = 0.0,
    cooldown: TotpCooldownGuard | None = None,
    load_instruments: bool | None = None,
) -> UpstoxBroker:
    """Build an Upstox broker from env credentials; no network call occurs yet."""
    environment = _environment("UPSTOX")
    if environment not in {"LIVE", "SANDBOX"}:
        raise SDKError(f"unsupported UPSTOX_ENVIRONMENT: {environment!r}")
    if expected_environment is not None and environment != expected_environment.strip().upper():
        raise SDKError(
            f"UPSTOX_ENVIRONMENT {environment!r} does not match runtime "
            f"environment {expected_environment!r}"
        )
    base_url, base_hft, base_v3 = _upstox_bases(environment)
    resolved_fetch = fetch or resolve_fetch(timeout)
    token_manager = _upstox_token_manager(resolved_fetch, environment, cooldown=cooldown)
    should_load_instruments = fetch is None if load_instruments is None else load_instruments
    instrument_loader = (
        _upstox_master_loader(resolved_fetch, strict=fetch is None)
        if should_load_instruments
        else None
    )
    # A static token is only required when no refresh manager can mint on demand.
    token = ""
    if token_manager is None:
        token = (
            _env("UPSTOX_SANDBOX_ACCESS_TOKEN")
            if environment == "SANDBOX"
            else _env("UPSTOX_ACCESS_TOKEN")
        )
    return UpstoxBroker.from_fetch(
        fetch=resolved_fetch,
        registry=registry,
        access_token=token,
        token_manager=token_manager,
        base_url=base_url,
        base_hft=base_hft,
        base_v3=base_v3,
        allow_order_operations=allow_order_operations,
        instrument_loader=instrument_loader,
        cache_ttl_seconds=cache_ttl_seconds,
    )


def build_broker_from_env(
    provider: str,
    *,
    fetch: JsonFetch | None = None,
    registry: InstrumentRegistry | None = None,
    expected_environment: str | None = None,
    allow_order_operations: bool = False,
    timeout: float = 30.0,
    cache_ttl_seconds: float = 0.0,
    cooldown: TotpCooldownGuard | None = None,
    load_instruments: bool | None = None,
) -> DhanBroker | UpstoxBroker:
    """Build the named live broker; paper remains owned by ``runtime.boot``."""
    name = provider.strip().lower()
    if name == "dhan":
        return build_dhan_from_env(
            fetch=fetch,
            registry=registry,
            expected_environment=expected_environment,
            allow_order_operations=allow_order_operations,
            timeout=timeout,
            cache_ttl_seconds=cache_ttl_seconds,
            cooldown=cooldown,
            load_instruments=load_instruments,
        )
    if name == "upstox":
        return build_upstox_from_env(
            fetch=fetch,
            registry=registry,
            expected_environment=expected_environment,
            allow_order_operations=allow_order_operations,
            timeout=timeout,
            cache_ttl_seconds=cache_ttl_seconds,
            cooldown=cooldown,
            load_instruments=load_instruments,
        )
    raise SDKError(f"unsupported live broker: {provider!r}")


__all__ = [
    "build_broker_from_env",
    "build_dhan_from_env",
    "build_upstox_from_env",
    "load_env_file",
    "provider_environment",
    "resolve_fetch",
]
