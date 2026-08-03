"""Dhan TOTP auto-token — probe-before-mint (mirror src token_ensure).

Policy:
1. Prefer store/env token when still valid — never mint.
2. Mint only when missing, expired, or broker_rejected (401/DH-901).
3. Mint at most once per ensure_token; TotpCooldownGuard blocks hammering.
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from plugins.brokers.common.constants import DHAN_COOLDOWN_SECONDS
from plugins.brokers.common.jwt_expiry import JwtExpiry
from plugins.brokers.common.token_lifecycle import TokenBroadcast
from plugins.brokers.common.totp_cooldown import (
    TotpCooldownGuard,
    TotpRateLimitError,
    atomic_write_text,
    exclusive_file_lock,
    process_lock,
)
from plugins.brokers.dhan.config import DhanConfig

HttpPost = Callable[[str, dict[str, str], float], dict[str, Any]]

# Phrasings Dhan uses when the TOTP mint is cooldown-blocked. Matched
# case-insensitively so a differently-worded rejection still surfaces as
# TotpRateLimitError (with remaining seconds) instead of being masked into
# the generic "TOTP unavailable or rejected" RuntimeError downstream.
# Markers are deliberately rate-limit-specific: generic "try again" is NOT
# included because a credential rejection ("invalid PIN, please try again")
# must keep surfacing as a plain rejection, never a cooldown.
_RATE_LIMIT_MARKERS = (
    "2 minute",
    "cooldown",
    "rate limit",
    "throttl",
    "too many",
)


def _is_rate_limit_message(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _RATE_LIMIT_MARKERS)


def _response_message(body: dict[str, Any]) -> str:
    """Extract Dhan's rejection text across legacy and current response shapes."""
    messages: list[str] = []
    for key in (
        "message",
        "errorMessage",
        "error_message",
        "errorCode",
        "error_code",
        "code",
    ):
        value = body.get(key)
        if value not in (None, ""):
            messages.append(str(value))
    nested = body.get("data")
    if isinstance(nested, dict):
        for key in (
            "message",
            "errorMessage",
            "error_message",
            "errorCode",
            "error_code",
            "code",
        ):
            value = nested.get(key)
            if value not in (None, ""):
                messages.append(str(value))
    return " ".join(messages).strip()


@dataclass
class _TokenRecord:
    access_token: str
    expires_at: float
    generation: int = 0
    issued_at: float = 0.0


class DhanTokenStore:
    def __init__(self, path: Path) -> None:
        self._path = path.resolve()
        self.lock_path = self._path.with_name(self._path.name + ".lock")

    def save(
        self,
        access_token: str,
        expires_at: float,
        *,
        generation: int = 0,
        issued_at: float | None = None,
    ) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            self._path,
            json.dumps(
                {
                    "access_token": access_token,
                    "expires_at": expires_at,
                    "expires_at_ms": int(expires_at * 1000),
                    "generation": generation,
                    "issued_at": issued_at if issued_at is not None else time.time(),
                    "source": "TOTP",
                }
            ),
        )

    def load(self) -> str | None:
        rec = self._read()
        return rec.access_token if rec else None

    def snapshot(self) -> _TokenRecord | None:
        return self._read()

    def is_valid(self, *, now: float | None = None) -> bool:
        rec = self._read()
        if rec is None:
            return False
        return _token_usable(rec.access_token, rec.expires_at, now=now)

    def invalidate(self) -> None:
        try:
            if self._path.exists():
                self._path.unlink()
        except OSError:
            pass

    def _read(self) -> _TokenRecord | None:
        if not self._path.exists():
            return None
        try:
            data = json.loads(self._path.read_text())
            token = str(data["access_token"])
            if "expires_at" in data and data["expires_at"] is not None:
                expires_at = float(data["expires_at"])
            elif "expires_at_ms" in data:
                expires_at = float(data["expires_at_ms"]) / 1000.0
            else:
                jwt_exp = JwtExpiry.parse_expiry_epoch(token)
                expires_at = jwt_exp if jwt_exp > 0 else 0.0
            return _TokenRecord(
                access_token=token,
                expires_at=expires_at,
                generation=int(data.get("generation", 0) or 0),
                issued_at=float(data.get("issued_at", 0.0) or 0.0),
            )
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            return None


def _token_usable(
    token: str,
    store_expires_at: float = 0.0,
    *,
    now: float | None = None,
) -> bool:
    if not token:
        return False
    clock = now if now is not None else time.time()
    jwt_exp = JwtExpiry.parse_expiry_epoch(token)
    if jwt_exp > 0:
        return jwt_exp > clock
    # A string that LOOKS like a JWT (3 segments) but can't be
    # decoded is corrupt — reject it so the manager force-refreshes
    # instead of trusting a garbage token until the broker rejects it.
    if JwtExpiry.is_jwt_like(token):
        return False
    if store_expires_at > 0:
        return store_expires_at > clock
    # Non-JWT static token: usable until broker_rejected
    return True


def _default_http_post(url: str, data: dict[str, str], timeout: float) -> dict[str, Any]:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


class DhanTotpClient:
    def __init__(
        self,
        config: DhanConfig,
        *,
        http_post: HttpPost | None = None,
        cooldown: TotpCooldownGuard | None = None,
    ) -> None:
        self._config = config
        self._http_post = http_post or _default_http_post
        self._cooldown = cooldown or TotpCooldownGuard(
            "dhan",
            state_path=config.cooldown_path,
        )

    def generate(self) -> str | None:
        if not self._config.has_totp:
            return None
        try:
            import pyotp
        except ImportError as exc:
            raise RuntimeError("pyotp required for Dhan TOTP — pip install pyotp") from exc

        # Validate local TOTP setup before reserving the broker attempt.
        totp_code = pyotp.TOTP(self._config.totp_secret).now()
        reserved_at = self._cooldown.acquire_attempt()
        payload = {
            "dhanClientId": self._config.client_id,
            "pin": self._config.pin,
            "totp": totp_code,
        }
        try:
            body = self._http_post(self._config.generate_token_url, payload, 15.0)
        except Exception:
            self._cooldown.release_attempt(reserved_at)
            raise

        try:
            message = _response_message(body)
            if _is_rate_limit_message(message):
                self._cooldown.record_rate_limited()
                raise TotpRateLimitError(
                    f"Dhan token rate limit: {message}",
                    remaining_seconds=self._cooldown.remaining_cooldown_seconds()
                    or DHAN_COOLDOWN_SECONDS,
                )
            if body.get("status") == "error":
                self._cooldown.release_attempt(reserved_at)
                return None
            data = body.get("data", body)
            token = ""
            if isinstance(data, dict):
                token = str(data.get("accessToken") or data.get("access_token") or "")
            if token:
                self._cooldown.record_success()
                return token
            self._cooldown.release_attempt(reserved_at)
            return None
        except TotpRateLimitError:
            raise
        except Exception:
            self._cooldown.release_attempt(reserved_at)
            raise


class DhanTokenManager:
    """Resolve access token with one in-flight refresh per token store."""

    def __init__(
        self,
        config: DhanConfig,
        *,
        totp: DhanTotpClient | None = None,
        store: DhanTokenStore | None = None,
    ) -> None:
        self._config = config
        self._store = store or DhanTokenStore(config.token_path)
        self._totp = totp or DhanTotpClient(config)
        self._broadcast = TokenBroadcast()
        self._memory = ""
        if self._store.is_valid():
            self._memory = self._store.load() or ""
        elif config.access_token and _token_usable(config.access_token):
            self._memory = config.access_token

    def register_receiver(self, receiver: Callable[[str], None]) -> Callable[[str], None]:
        """Notified with the new token whenever ensure_token() mints one."""
        return self._broadcast.register(receiver)

    def ensure_token(
        self,
        *,
        force_refresh: bool = False,
        rejected_token: str | None = None,
    ) -> str:
        # Capture state before waiting. A force-refresh caller that started
        # during another refresh must reuse that newer token; a caller that
        # started afterward may intentionally refresh again.
        observed_memory = self._memory
        observed_store = self._store.load()
        with process_lock(self._store.lock_path), exclusive_file_lock(self._store.lock_path):
            return self._ensure_token_locked(
                force_refresh=force_refresh,
                rejected_token=rejected_token,
                observed_memory=observed_memory,
                observed_store=observed_store,
            )

    def _ensure_token_locked(
        self,
        *,
        force_refresh: bool,
        rejected_token: str | None,
        observed_memory: str,
        observed_store: str | None,
    ) -> str:
        snapshot = self._store.snapshot()
        stored = snapshot.access_token if snapshot else None
        stored_is_valid = bool(stored and self._store.is_valid())

        if rejected_token is not None:
            if stored_is_valid and stored != rejected_token:
                self._memory = stored  # type: ignore[assignment]
                self._config.access_token = stored  # type: ignore[assignment]
                return stored  # type: ignore[return-value]
            force_refresh = True

        if force_refresh:
            # A different manager/process may have refreshed while this caller
            # waited. Reuse that token; only mint when the store still contains
            # this manager's rejected/expired token (or no usable token).
            if stored_is_valid and stored != observed_store and stored != observed_memory:
                self._memory = stored  # type: ignore[assignment]
                self._config.access_token = stored  # type: ignore[assignment]
                return stored  # type: ignore[return-value]
            self._memory = ""
            self._config.access_token = ""
            self._store.invalidate()
        elif self._memory and _token_usable(self._memory):
            jwt_exp = JwtExpiry.parse_expiry_epoch(self._memory)
            if jwt_exp <= 0 or jwt_exp - time.time() > self._config.refresh_buffer_seconds:
                return self._memory
        elif stored_is_valid and stored:
            self._memory = stored
            jwt_exp = JwtExpiry.parse_expiry_epoch(stored)
            if jwt_exp <= 0 or jwt_exp - time.time() > self._config.refresh_buffer_seconds:
                return stored
        elif self._config.access_token and _token_usable(self._config.access_token):
            self._memory = self._config.access_token
            return self._memory

        if self._config.has_totp:
            token = self._totp.generate()
            if token:
                expires_at = JwtExpiry.parse_expiry_epoch(token)
                if expires_at < 0:
                    expires_at = time.time() + self._config.token_ttl_seconds
                generation = (snapshot.generation if snapshot else 0) + 1
                self._store.save(token, expires_at=expires_at, generation=generation)
                self._memory = token
                self._config.access_token = token
                self._broadcast.broadcast(token)
                return token
            if force_refresh:
                raise RuntimeError("Dhan force refresh failed: TOTP unavailable or rejected")
        if self._config.access_token and not force_refresh:
            self._memory = self._config.access_token
            return self._memory
        raise RuntimeError("Dhan authenticate failed: no access_token and TOTP unavailable")

    def current(self) -> str:
        return self._memory or self._config.access_token or (self._store.load() or "")

    def is_expiring_soon(self, *, within: float | None = None) -> bool:
        """True when the current token will exceed the refresh buffer soon.

        Lets the app warn before a mid-session expiry instead of
        only finding out on the next 401. Mirrors the proactive-refresh
        check inside ensure_token().
        """
        import time

        token = self.current()
        if not token:
            return True  # no token -> needs (re)mint now
        jwt_exp = JwtExpiry.parse_expiry_epoch(token)
        if jwt_exp <= 0:
            # No JWT expiry (static token) — trust until broker rejects.
            return False
        buffer = self._config.refresh_buffer_seconds if within is None else within
        return jwt_exp - time.time() <= buffer

    def token_status(self) -> dict[str, object]:
        """Health snapshot for mass_status() / a liveness probe."""

        token = self.current()
        jwt_exp = JwtExpiry.parse_expiry_epoch(token) if token else -1.0
        return {
            "has_token": bool(token),
            "expires_at": jwt_exp if jwt_exp > 0 else None,
            "expiring_soon": self.is_expiring_soon(),
        }
