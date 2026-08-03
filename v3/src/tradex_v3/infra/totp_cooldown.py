"""Durable cross-process TOTP cooldown guard (G3) — mirror v2
``src/plugins/brokers/common/totp_cooldown.py``.

Broker login APIs enforce OTP/TOTP lockouts (Dhan: once per 2 minutes;
Upstox: 10 minutes). This guard keeps local processes from hammering those
endpoints across restarts. No sleeps/polling — callers raise
:class:`TotpRateLimitError` with ``remaining_seconds`` and stop.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import ClassVar

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows uses msvcrt below
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX uses fcntl above
    msvcrt = None  # type: ignore[assignment]

from tradex_v3.domain.errors import RateLimitError
from tradex_v3.infra.paths import default_totp_cooldown_path

DHAN_COOLDOWN_SECONDS = 120.0
UPSTOX_COOLDOWN_SECONDS = 600.0
DEFAULT_COOLDOWN_SECONDS = DHAN_COOLDOWN_SECONDS
BROKER_COOLDOWN_SECONDS: dict[str, float] = {
    "dhan": DHAN_COOLDOWN_SECONDS,
    "upstox": UPSTOX_COOLDOWN_SECONDS,
}

_PROCESS_LOCKS_GUARD = threading.Lock()
_PROCESS_LOCKS: dict[Path, threading.RLock] = {}


def process_lock(path: Path) -> threading.RLock:
    """Return the in-process single-flight lock for one shared state file."""
    key = path.resolve()
    with _PROCESS_LOCKS_GUARD:
        return _PROCESS_LOCKS.setdefault(key, threading.RLock())


def atomic_write_text(path: Path, content: str) -> None:
    """Replace a same-directory file atomically, without exposing partial JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with temp.open("w") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        if fcntl is not None:
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        with suppress(FileNotFoundError):
            temp.unlink()


@contextmanager
def exclusive_file_lock(path: Path) -> Iterator[bool]:
    """Advisory cross-process lock; yields whether acquisition had to wait."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as handle:
        waited = False
        if fcntl is not None:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                waited = True
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        elif msvcrt is not None:  # pragma: no cover - Windows only
            handle.seek(0)
            if handle.tell() == 0:
                handle.write("0")
                handle.flush()
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                waited = True
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:  # pragma: no cover - unsupported platform
            raise RuntimeError("no supported cross-process file-lock implementation")
        try:
            yield waited
        finally:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:  # pragma: no cover - Windows only
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


class TotpRateLimitError(RateLimitError):
    """Raised when TOTP generation is blocked by local or broker cooldown."""

    def __init__(self, message: str, *, remaining_seconds: float = 0.0) -> None:
        super().__init__(message)
        self.remaining_seconds = remaining_seconds


class TotpCooldownGuard:
    """Shared cooldown tracker for TOTP token generation attempts."""

    _class_lock: ClassVar[threading.Lock] = threading.Lock()
    _instances: ClassVar[dict[str, TotpCooldownGuard]] = {}

    def __init__(
        self,
        broker: str,
        cooldown_seconds: float | None = None,
        state_path: Path | None = None,
    ) -> None:
        self._broker = broker.lower()
        self._cooldown_seconds = (
            cooldown_seconds
            if cooldown_seconds is not None
            else BROKER_COOLDOWN_SECONDS.get(self._broker, DEFAULT_COOLDOWN_SECONDS)
        )
        self._state_path = (state_path or default_totp_cooldown_path(self._broker)).resolve()
        self._lock_path = self._state_path.with_name(self._state_path.name + ".lock")
        self._last_attempt_at: float | None = None
        self._last_success_at: float | None = None
        self._load_state()

    @classmethod
    def for_broker(cls, broker: str) -> TotpCooldownGuard:
        """Return the process-shared guard for a broker (broker-default cooldown).

        Deliberately no cooldown override: the singleton is keyed by broker, so
        an override would silently couple unrelated callers. Tests construct a
        fresh ``TotpCooldownGuard`` directly when they need a custom window.
        """
        key = broker.lower()
        with cls._class_lock:
            if key not in cls._instances:
                cls._instances[key] = cls(key)
            return cls._instances[key]

    def _load_state(self) -> None:
        self._last_attempt_at = None
        self._last_success_at = None
        if not self._state_path.exists():
            return
        try:
            data = json.loads(self._state_path.read_text())
            self._last_attempt_at = _coerce_wall_clock(data.get("last_attempt_at"))
            self._last_success_at = _coerce_wall_clock(data.get("last_success_at"))
            # legacy v2 field — treat as attempt timestamp
            if self._last_attempt_at is None:
                self._last_attempt_at = _coerce_wall_clock(data.get("rate_limited_at"))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return

    def _persist_state(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "broker": self._broker,
                "last_attempt_at": self._last_attempt_at,
                "last_success_at": self._last_success_at,
            },
            indent=2,
        )
        atomic_write_text(self._state_path, payload)

    def _remaining_unlocked(self) -> float:
        if self._last_attempt_at is None:
            return 0.0
        elapsed = time.time() - self._last_attempt_at
        return max(0.0, self._cooldown_seconds - elapsed)

    def remaining_cooldown_seconds(self) -> float:
        with process_lock(self._lock_path), exclusive_file_lock(self._lock_path):
            self._load_state()
            return self._remaining_unlocked()

    def _raise_if_blocked_unlocked(self) -> None:
        remaining = self._remaining_unlocked()
        if remaining > 0:
            raise TotpRateLimitError(
                f"{self._broker} TOTP cooldown active; retry in {remaining:.0f}s",
                remaining_seconds=remaining,
            )

    def check_allowed(self) -> None:
        with process_lock(self._lock_path), exclusive_file_lock(self._lock_path):
            self._load_state()
            self._raise_if_blocked_unlocked()

    def acquire_attempt(self) -> float:
        """Atomically verify cooldown and reserve the next broker attempt."""
        with process_lock(self._lock_path), exclusive_file_lock(self._lock_path):
            self._load_state()
            self._raise_if_blocked_unlocked()
            reserved_at = time.time()
            self._last_attempt_at = reserved_at
            self._persist_state()
            return reserved_at

    def release_attempt(self, reserved_at: float) -> None:
        """Release one failed reservation without clearing newer state."""
        with process_lock(self._lock_path), exclusive_file_lock(self._lock_path):
            self._load_state()
            if self._last_attempt_at != reserved_at:
                return
            self._last_attempt_at = self._last_success_at
            self._persist_state()

    def record_success(self) -> None:
        with process_lock(self._lock_path), exclusive_file_lock(self._lock_path):
            self._load_state()
            now = time.time()
            self._last_attempt_at = now
            self._last_success_at = now
            self._persist_state()

    def record_rate_limited(self) -> None:
        """Record a broker rate limit without overwriting a newer success."""
        with process_lock(self._lock_path), exclusive_file_lock(self._lock_path):
            self._load_state()
            if (
                self._last_success_at is not None
                and self._last_attempt_at is not None
                and self._last_success_at >= self._last_attempt_at
            ):
                return
            self._last_attempt_at = time.time()
            self._persist_state()


def _coerce_wall_clock(value: object) -> float | None:
    try:
        ts = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    # Ignore old monotonic timestamps (meaningless after restart)
    if ts < 1_000_000_000:
        return None
    return ts


__all__ = [
    "BROKER_COOLDOWN_SECONDS",
    "DHAN_COOLDOWN_SECONDS",
    "TotpCooldownGuard",
    "TotpRateLimitError",
    "UPSTOX_COOLDOWN_SECONDS",
    "atomic_write_text",
    "exclusive_file_lock",
    "process_lock",
]
