"""Token lifecycle — durable generation-aware state, broadcast, scheduler (N2/N3, D-22)."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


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


class DurableTokenManager:
    """Generation-aware manager persisted to a JSON state file (N2)."""

    def __init__(self, state_path: str | Path, totp: Any | None = None) -> None:
        self._path = Path(state_path)
        self._totp = totp
        self._lock = threading.Lock()

    def ensure_token(
        self,
        *,
        force_refresh: bool = False,
        rejected_token: str | None = None,
    ) -> str:
        with self._lock:
            state = self._load()
            if rejected_token is not None and state is not None:
                if rejected_token != state.token:
                    # Stale 401 for an older generation — reuse the current durable token.
                    return state.token
                # Current token was rejected — mint a new generation (401-once).
                return self._mint(state.generation, use_totp=True)
            # Plain/forced refresh: mint a fresh durable generation.
            generation = state.generation if state is not None else 0
            return self._mint(generation, use_totp=False)

    def current(self) -> str:
        state = self._load()
        return state.token if state is not None else ""

    def _mint(self, generation: int, *, use_totp: bool) -> str:
        if use_totp and self._totp is not None:
            self._totp.generate()
        next_gen = generation + 1
        token = f"gen-{next_gen}"
        state = _TokenState(
            generation=next_gen,
            token=token,
            issued_at=datetime.now(UTC).isoformat(),
        )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps(
                {
                    "generation": state.generation,
                    "token": state.token,
                    "issued_at": state.issued_at,
                }
            )
        )
        return token

    def _load(self) -> _TokenState | None:
        if not self._path.exists():
            return None
        try:
            data = json.loads(self._path.read_text())
        except (json.JSONDecodeError, OSError):
            return None
        return _TokenState(
            generation=int(data.get("generation", 0)),
            token=str(data.get("token", "")),
            issued_at=str(data.get("issued_at", "")),
        )


__all__ = ["DurableTokenManager", "TokenBroadcast", "TokenLifecyclePort", "TokenRefreshScheduler"]
