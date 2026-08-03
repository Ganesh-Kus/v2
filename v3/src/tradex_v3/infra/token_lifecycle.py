"""Token lifecycle — durable generation-aware state, broadcast, scheduler (N2/N3, D-22).

The manager accepts an injected ``mint`` strategy (Dhan TOTP, Upstox OAuth
refresh, or a test double). Without a strategy it preserves the legacy
deterministic ``gen-N`` behavior so existing synthetic tests keep working.
With a strategy it reuses a valid durable token until the refresh buffer,
mints on demand, and refreshes on 401 exactly once per generation.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from tradex_v3.domain.errors import RateLimitError
from tradex_v3.infra.totp_cooldown import (
    TotpCooldownGuard,
    atomic_write_text,
    exclusive_file_lock,
    process_lock,
)


@runtime_checkable
class TokenLifecyclePort(Protocol):
    """Generation-aware token manager (D-22). A rejected token may only mint a
    new generation when it is the current durable generation."""

    def ensure_token(
        self,
        *,
        force_refresh: bool = False,
        rejected_token: str | None = None,
    ) -> str: ...
    def current(self) -> str: ...


@dataclass(frozen=True, slots=True)
class TokenMintResult:
    """Result of a real provider mint (TOTP generate or OAuth refresh).

    ``expires_at`` uses the same clock as the ``DurableTokenManager``
    (wall-clock seconds by default) and may be ``None`` when the provider
    gives no expiry — the token is then trusted until a 401.
    ``refresh_token`` is persisted for providers that rotate it (Upstox).
    """

    token: str
    expires_at: float | None = None
    refresh_token: str | None = None


MintStrategy = Callable[[], str | TokenMintResult]


class TokenBroadcast:
    """Fan-out of token refreshes with per-receiver error isolation."""

    def __init__(self) -> None:
        self._receivers: list[Callable[[str], None]] = []

    def register(self, receiver: Callable[[str], None]) -> Callable[[str], None]:
        self._receivers.append(receiver)
        return receiver

    def broadcast(self, new_token: str) -> int:
        for receiver in list(self._receivers):
            try:
                receiver(new_token)
            except Exception:  # noqa: BLE001 — isolation is the contract
                continue
        return len(self._receivers)

    def receiver_count(self) -> int:
        return len(self._receivers)


class TokenRefreshScheduler:
    """Background refresh loop; never mints outside the manager's generation gate."""

    def __init__(self, manager: TokenLifecyclePort, interval_seconds: float) -> None:
        self._manager = manager
        self._interval = interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._refresh_count = 0
        self._error_count = 0

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout_seconds: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_seconds)
            self._thread = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def refresh_now(self) -> bool:
        try:
            self._manager.ensure_token()
        except Exception:  # noqa: BLE001 — error_count is the contract
            self._error_count += 1
            return False
        self._refresh_count += 1
        return True

    def refresh_count(self) -> int:
        return self._refresh_count

    def error_count(self) -> int:
        return self._error_count

    def _run(self) -> None:
        while not self._stop_event.wait(self._interval):
            self.refresh_now()


@dataclass(frozen=True, slots=True)
class _TokenState:
    generation: int
    token: str
    issued_at: str
    expires_at: float | None = None
    refresh_token: str | None = None


class DurableTokenManager:
    """Generation-aware manager persisted to a JSON state file (N2).

    * No ``mint`` strategy → legacy synthetic ``gen-N`` behavior (existing
      test doubles keep working).
    * With ``mint`` → production behavior: reuse valid durable token until
      ``expires_at - refresh_buffer``, mint when missing/expired, and only
      mint on 401 when the rejected token is the current generation.
    * ``state_path=None`` keeps state in memory only (no file I/O).
    """

    def __init__(
        self,
        state_path: str | Path | None,
        mint: MintStrategy | None = None,
        totp: Any | None = None,
        *,
        refresh_buffer_seconds: float = 0.0,
        # Wall-clock seconds: ``TokenMintResult.expires_at`` is epoch-based and
        # the legacy ``gen-N`` path never sets ``expires_at``, so a monotonic
        # default would silently disable proactive expiry reuse.
        clock: Callable[[], float] = time.time,
        # Durable cross-process TOTP cooldown guard (G3). When set, every mint
        # attempt goes through ``acquire_attempt()`` first — raising
        # ``TotpRateLimitError`` with remaining seconds when a broker window is
        # active — and records success / rate-limit / release on the outcome.
        # Valid-token reuse (probe-before-mint) never touches the guard.
        cooldown: TotpCooldownGuard | None = None,
    ) -> None:
        self._path = Path(state_path) if state_path is not None else None
        self._mint = mint
        self._totp = totp
        self._buffer = refresh_buffer_seconds
        self._clock = clock
        self._cooldown = cooldown
        self._lock = threading.Lock()
        self._memory: _TokenState | None = None
        self._highest_generation = 0
        self._state_lock_path = (
            self._path.with_name(self._path.name + ".lock") if self._path is not None else None
        )
        self._generation_path = (
            self._path.with_name(self._path.name + ".generation")
            if self._path is not None
            else None
        )

    def ensure_token(
        self,
        *,
        force_refresh: bool = False,
        rejected_token: str | None = None,
    ) -> str:
        with self._lock:
            if self._state_lock_path is None:
                return self._ensure_token_locked(force_refresh, rejected_token)
            # Token generation is a cross-process single-flight operation. Hold
            # the shared lock through the decision and persistence so two
            # processes cannot mint from the same durable generation.
            with process_lock(self._state_lock_path), exclusive_file_lock(self._state_lock_path):
                state = self._load(force_disk=True)
                return self._ensure_token_from_state(state, force_refresh, rejected_token)

    def _ensure_token_locked(self, force_refresh: bool, rejected_token: str | None) -> str:
        state = self._load()
        return self._ensure_token_from_state(state, force_refresh, rejected_token)

    def _ensure_token_from_state(
        self,
        state: _TokenState | None,
        force_refresh: bool,
        rejected_token: str | None,
    ) -> str:
        if rejected_token is not None and state is not None:
            if rejected_token != state.token:
                # Stale 401 for an older generation — reuse the current durable token.
                return state.token
            # Current token was rejected — mint a new generation (401-once).
            return self._mint_and_persist(state, use_totp=True)
        if (
            self._mint is not None
            and not force_refresh
            and state is not None
            and not self._expired(state)
        ):
            return state.token
        return self._mint_and_persist(state, use_totp=False)

    def current(self) -> str:
        state = self._load(force_disk=self._path is not None)
        return state.token if state is not None else ""

    def persisted_refresh_token(self) -> str:
        """Return the refresh token persisted with the current durable state ("" if none)."""
        state = self._load(force_disk=self._path is not None)
        return state.refresh_token or "" if state is not None else ""

    def _expired(self, state: _TokenState) -> bool:
        if state.expires_at is None:
            return False
        return self._clock() + self._buffer >= state.expires_at

    def _mint_and_persist(self, state: _TokenState | None, *, use_totp: bool) -> str:
        generation = state.generation if state is not None else self._highest_generation
        if self._mint is not None:
            if self._cooldown is not None:
                reserved_at = self._cooldown.acquire_attempt()
                try:
                    result = self._mint()
                except RateLimitError:
                    # A broker rate-limit rejection persists into the guard so
                    # the next attempt fails fast instead of hammering (G3).
                    self._cooldown.record_rate_limited()
                    raise
                except Exception:  # noqa: BLE001 — a network failure is not a TOTP attempt
                    self._cooldown.release_attempt(reserved_at)
                    raise
                self._cooldown.record_success()
            else:
                result = self._mint()
            if isinstance(result, TokenMintResult):
                token, expires_at, refresh_token = (
                    result.token,
                    result.expires_at,
                    result.refresh_token,
                )
            else:
                token, expires_at, refresh_token = str(result), None, None
        else:
            # Legacy deterministic path used by existing synthetic test doubles.
            if use_totp and self._totp is not None:
                self._totp.generate()
            token, expires_at, refresh_token = f"gen-{generation + 1}", None, None
        # Trust-until-rejected clamp: a token minted with a lifetime already
        # within the refresh buffer (or past) must still be reused between reads
        # instead of re-minting on every request. Only a definitive 401/403 (via
        # ``rejected_token``) or an explicit ``force_refresh`` may replace it.
        if expires_at is not None and expires_at <= self._clock() + self._buffer:
            expires_at = None
        next_gen = generation + 1
        new_state = _TokenState(
            generation=next_gen,
            token=token,
            issued_at=datetime.now(UTC).isoformat(),
            expires_at=expires_at,
            refresh_token=refresh_token,
        )
        self._save(new_state)
        return token

    def _save(self, state: _TokenState) -> None:
        self._highest_generation = max(self._highest_generation, state.generation)
        self._memory = state
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._generation_path is not None:
            atomic_write_text(self._generation_path, str(self._highest_generation))
        atomic_write_text(
            self._path,
            json.dumps(
                {
                    "generation": state.generation,
                    "token": state.token,
                    "issued_at": state.issued_at,
                    "expires_at": state.expires_at,
                    "refresh_token": state.refresh_token,
                }
            ),
        )

    def _read_generation_marker(self) -> int:
        if self._generation_path is None or not self._generation_path.exists():
            return 0
        try:
            return max(0, int(self._generation_path.read_text().strip()))
        except (OSError, ValueError):
            return 0

    def _load(self, *, force_disk: bool = False) -> _TokenState | None:
        if self._path is None:
            return self._memory
        # The normal in-process fast path is safe only outside a cross-process
        # decision. Callers holding the shared state lock force a disk reload;
        # ``current()`` also reloads so another manager's generation is visible.
        if not force_disk and self._memory is not None and not self._expired(self._memory):
            return self._memory
        marker_generation = self._read_generation_marker()
        self._highest_generation = max(self._highest_generation, marker_generation)
        if not self._path.exists():
            self._memory = None
            return None
        try:
            data = json.loads(self._path.read_text())
        except (json.JSONDecodeError, OSError):
            # Do not continue using a possibly deleted/corrupt durable token;
            # the next ensure call must re-establish state under the lock. The
            # sidecar preserves the last published generation across processes.
            self._memory = None
            return None
        # v2 (legacy) durable files write ``access_token`` + ``expires_at_ms``;
        # read both key families so a valid v2 LIVE token survives the migration
        # and probe-before-mint reuses it instead of forcing a mint.
        raw_expires = data.get("expires_at")
        if raw_expires is None and data.get("expires_at_ms") is not None:
            raw_expires = float(data["expires_at_ms"]) / 1000.0
        raw_refresh = data.get("refresh_token")
        state = _TokenState(
            generation=int(data.get("generation", 0)),
            token=str(data.get("token") or data.get("access_token") or ""),
            issued_at=str(data.get("issued_at", "")),
            expires_at=float(raw_expires) if raw_expires is not None else None,
            refresh_token=str(raw_refresh) if raw_refresh else None,
        )
        self._highest_generation = max(self._highest_generation, state.generation)
        self._memory = state
        return state


__all__ = [
    "DurableTokenManager",
    "MintStrategy",
    "TokenBroadcast",
    "TokenLifecyclePort",
    "TokenMintResult",
    "TokenRefreshScheduler",
]
