"""Provider token mint strategies (D-22): Dhan TOTP and Upstox OAuth refresh.

Everything here is stdlib-only (no pyotp/requests dependency) so the v3 package
stays dependency-free. Mints return :class:`TokenMintResult` consumed by
:class:`DurableTokenManager`. Network calls use the same injected JSON
``fetch`` callable as the rest of the provider stack, keeping tests credential-
and network-free.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import struct
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from tradex_v3.domain.errors import AuthenticationError, RateLimitError
from tradex_v3.infra.token_lifecycle import MintStrategy, TokenMintResult

Fetch = Callable[..., tuple[int, Any]]


_FORM_HEADERS = {"Content-Type": "application/x-www-form-urlencoded"}

# Phrasings providers use when a token mint is cooldown/rate-limit blocked.
# Matched case-insensitively so a differently-worded rejection still surfaces
# as the typed RateLimitError instead of a generic AuthenticationError. Generic
# "try again" is deliberately excluded — a credential rejection ("Invalid PIN,
# please try again") must stay an AuthenticationError, never a rate limit.
_RATE_LIMIT_MARKERS = (
    "2 minute",
    "cooldown",
    "rate limit",
    "throttl",
    "too many",
    "udapi100500",
    "10 min",
    "maximum number",
    "generate an otp",
)


def _is_rate_limit_message(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _RATE_LIMIT_MARKERS)


def _form_post(fetch: Fetch, url: str, fields: dict[str, str]) -> tuple[int, Any]:
    """POST form-encoded fields (OAuth/token endpoints reject JSON bodies)."""
    return fetch("POST", url, data=urlencode(fields), headers=_FORM_HEADERS)


# ---------------------------------------------------------------------------
# RFC 6238 TOTP (stdlib-only; pyotp-compatible for standard 30s/6-digit SHA1)
# ---------------------------------------------------------------------------


def totp_code(secret: str, *, step: int = 30, digits: int = 6, at: float | None = None) -> str:
    """Compute an RFC 6238 TOTP code from a base32 secret."""
    raw = secret.upper().replace(" ", "")
    padding = "=" * ((8 - len(raw) % 8) % 8)
    try:
        key = base64.b32decode(raw + padding)
    except Exception as exc:  # noqa: BLE001 — bad base32 is a credential problem
        raise AuthenticationError("invalid TOTP secret (expected base32)") from exc
    counter = int((at if at is not None else time.time()) // step)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return f"{code:0{digits}d}"


def jwt_expiry(token: str) -> float | None:
    """Best-effort JWT ``exp`` extraction; returns None when not decodable."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        exp = data.get("exp")
        return float(exp) if exp is not None else None
    except Exception:  # noqa: BLE001 — expiry is best-effort, not a contract
        return None


def _require_mapping(body: object, provider: str) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise AuthenticationError(f"{provider} token mint returned a non-object response")
    return body


def _extract_message(data: dict[str, Any]) -> str:
    """Join the provider's human-readable error text across every key spelling
    Dhan/Upstox use (``message``, ``error``, ``error_message``, camelCase
    ``errorMessage``, OAuth ``error_description``/``errorCode``). Without the
    camelCase variants a rejection like ``{"status": "error",
    "errorMessage": "Invalid TOTP"}`` degrades to the misleading generic
    "missing accessToken" — masking the real reason and the rate-limit type."""
    return " ".join(
        str(data.get(key) or "")
        for key in (
            "message",
            "error",
            "error_message",
            "errorMessage",
            "error_description",
            "errorCode",
        )
        if data.get(key)
    ).strip()


# ---------------------------------------------------------------------------
# Dhan — TOTP access-token generation
# ---------------------------------------------------------------------------


def dhan_totp_mint(
    *,
    fetch: Fetch,
    client_id: str,
    pin: str,
    totp_secret: str,
    token_url: str = "https://auth.dhan.co/app/generateAccessToken",
    clock: Callable[[], float] = time.time,
) -> MintStrategy:
    """Build a Dhan token mint that POSTs client id + pin + TOTP.

    Response shape (v2): ``{"status": "success", "data": {"accessToken": ...}}``.
    """

    def mint() -> TokenMintResult:
        code = totp_code(totp_secret, at=clock())
        status, body = _form_post(
            fetch,
            token_url,
            {"dhanClientId": client_id, "pin": pin, "totp": code},
        )
        data = _require_mapping(body, "Dhan")
        if status not in {200, 201}:
            # Only known message fields — never dump the raw body (it could echo
            # submitted PIN/TOTP fields back into an exception string).
            message = _extract_message(data)
            if _is_rate_limit_message(message):
                raise RateLimitError(f"Dhan token rate limited (HTTP {status}): {message}")
            raise AuthenticationError(f"Dhan token mint failed (HTTP {status}): {message}")
        inner = data.get("data") if isinstance(data.get("data"), dict) else {}
        token = inner.get("accessToken", inner.get("access_token"))
        if not token:
            # Dhan returns HTTP 200 + status:error for TOTP rate limits — never
            # mask that as a misleading "missing accessToken".
            message = _extract_message(data)
            if _is_rate_limit_message(message):
                raise RateLimitError(f"Dhan token rate limited: {message}")
            if message:
                raise AuthenticationError(f"Dhan token mint rejected: {message}")
            raise AuthenticationError("Dhan token mint response missing accessToken")
        token = str(token)
        return TokenMintResult(token=token, expires_at=jwt_expiry(token))

    return mint


# ---------------------------------------------------------------------------
# Upstox — OAuth2 refresh-token exchange
# ---------------------------------------------------------------------------
# The initial authorization-code flow requires a browser/user consent, which a
# headless SDK cannot automate. We support the server-side refresh grant only;
# the initial refresh_token must be obtained once via the standard Upstox OAuth
# redirect (or TOTP flow) and stored in config/state.


def upstox_refresh_mint(
    *,
    fetch: Fetch,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    refresh_token: str,
    token_url: str = "https://api.upstox.com/v2/login/authorization/token",
    clock: Callable[[], float] = time.time,
) -> MintStrategy:
    """Build an Upstox token mint that exchanges the refresh token for a fresh
    access token via ``grant_type=refresh_token`` (form-encoded POST)."""

    def mint() -> TokenMintResult:
        status, body = _form_post(
            fetch,
            token_url,
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )
        data = _require_mapping(body, "Upstox")
        if status not in {200, 201}:
            message = str(data.get("error_description") or data.get("error") or data)
            if _is_rate_limit_message(message):
                raise RateLimitError(
                    f"Upstox token refresh rate limited (HTTP {status}): {message}"
                )
            raise AuthenticationError(f"Upstox token refresh failed (HTTP {status}): {message}")
        token = data.get("access_token")
        if not token:
            raise AuthenticationError("Upstox token refresh response missing access_token")
        expires_in = data.get("expires_in")
        expires_at = (
            clock() + float(expires_in)
            if isinstance(expires_in, (int, float))
            else jwt_expiry(str(token))
        )
        return TokenMintResult(
            token=str(token),
            expires_at=expires_at,
            refresh_token=str(data.get("refresh_token") or refresh_token),
        )

    return mint


__all__ = [
    "dhan_totp_mint",
    "jwt_expiry",
    "totp_code",
    "upstox_refresh_mint",
]
