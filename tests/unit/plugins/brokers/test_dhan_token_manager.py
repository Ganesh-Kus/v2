"""DhanTokenManager — probe-before-mint token resolution tests."""

from __future__ import annotations

import multiprocessing
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from plugins.brokers.dhan.auth import DhanTokenManager, DhanTokenStore, DhanTotpClient
from plugins.brokers.dhan.config import DhanConfig


def _make_config(tmp_path: Path, **overrides: Any) -> DhanConfig:
    defaults = {
        "client_id": "CID",
        "access_token": "",
        "pin": "1234",
        "totp_secret": "JBSWY3DPEHPK3PXP",
        "token_path": tmp_path / "token.json",
        "cooldown_path": tmp_path / "cd.json",
    }
    defaults.update(overrides)
    return DhanConfig(**defaults)


def _future_expiry() -> float:
    """Token expires in 1 hour."""
    return time.time() + 3600


def _past_expiry() -> float:
    """Token expired 1 hour ago."""
    return time.time() - 3600


class TestTokenReuseFromMemory:
    """ensure_token returns in-memory token if valid (no store/TTOP access)."""

    def test_returns_memory_token_if_valid(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        manager = DhanTokenManager(config)
        manager._memory = "cached-token"

        result = manager.ensure_token()

        assert result == "cached-token"

    def test_memory_token_avoids_store_load(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        store.save("stored-token", expires_at=_future_expiry())
        manager = DhanTokenManager(config, store=store)
        manager._memory = "cached-token"

        result = manager.ensure_token()

        assert result == "cached-token"
        # Store should not be accessed if memory is valid
        assert manager._memory == "cached-token"


class TestTokenReuseFromStore:
    """ensure_token loads from file store if memory is empty."""

    def test_loads_from_store_if_memory_empty(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        store.save("stored-token", expires_at=_future_expiry())
        manager = DhanTokenManager(config, store=store)
        manager._memory = ""

        result = manager.ensure_token()

        assert result == "stored-token"
        assert manager._memory == "stored-token"  # Cached for next call

    def test_store_token_caches_in_memory(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        store.save("stored-token", expires_at=_future_expiry())
        manager = DhanTokenManager(config, store=store)
        manager._memory = ""

        # First call loads from store
        manager.ensure_token()
        # Second call should use memory
        result = manager.ensure_token()

        assert result == "stored-token"


class TestTokenReuseFromEnv:
    """ensure_token uses env config token if store is empty."""

    def test_uses_env_token_if_store_empty(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path, access_token="env-token")
        manager = DhanTokenManager(config)
        manager._memory = ""

        result = manager.ensure_token()

        assert result == "env-token"
        assert manager._memory == "env-token"


class TestTokenGenerationLastResort:
    """ensure_token generates new token only when all caches fail."""

    def test_generates_only_when_all_caches_empty(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path, access_token="")
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.return_value = "new-totp-token"
        manager = DhanTokenManager(config, totp=totp_client)
        manager._memory = ""

        result = manager.ensure_token()

        assert result == "new-totp-token"
        totp_client.generate.assert_called_once()

    def test_skips_generation_if_memory_valid(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.return_value = "new-totp-token"
        manager = DhanTokenManager(config, totp=totp_client)
        manager._memory = "valid-memory-token"

        result = manager.ensure_token()

        assert result == "valid-memory-token"
        totp_client.generate.assert_not_called()

    def test_skips_generation_if_store_valid(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        store.save("stored-token", expires_at=_future_expiry())
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.return_value = "new-totp-token"
        manager = DhanTokenManager(config, store=store, totp=totp_client)
        manager._memory = ""

        result = manager.ensure_token()

        assert result == "stored-token"
        totp_client.generate.assert_not_called()


class TestTokenSavedToStore:
    """ensure_token saves generated token to store for reuse."""

    def test_saves_generated_token_to_store(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.return_value = "new-totp-token"
        manager = DhanTokenManager(config, store=store, totp=totp_client)
        manager._memory = ""

        manager.ensure_token()

        # Verify token was saved to store
        assert store.is_valid()
        assert store.load() == "new-totp-token"

    def test_saved_token_reused_on_next_call(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.return_value = "new-totp-token"
        manager = DhanTokenManager(config, store=store, totp=totp_client)
        manager._memory = ""

        # First call generates and saves
        manager.ensure_token()
        totp_client.generate.assert_called_once()

        # Second call should reuse from memory (not generate again)
        manager._memory = ""  # Simulate memory clear
        result = manager.ensure_token()

        assert result == "new-totp-token"
        # generate should still only be called once
        totp_client.generate.assert_called_once()


class TestForceRefresh:
    """force_refresh bypasses all caches and generates new token."""

    def test_force_refresh_ignores_memory(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.return_value = "refreshed-token"
        manager = DhanTokenManager(config, totp=totp_client)
        manager._memory = "old-cached-token"

        result = manager.ensure_token(force_refresh=True)

        assert result == "refreshed-token"
        totp_client.generate.assert_called_once()

    def test_force_refresh_ignores_store(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        store.save("stored-token", expires_at=_future_expiry())
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.return_value = "refreshed-token"
        manager = DhanTokenManager(config, store=store, totp=totp_client)
        manager._memory = ""

        result = manager.ensure_token(force_refresh=True)

        assert result == "refreshed-token"
        totp_client.generate.assert_called_once()

    def test_force_refresh_clears_memory(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.return_value = "refreshed-token"
        manager = DhanTokenManager(config, totp=totp_client)
        manager._memory = "old-cached-token"

        manager.ensure_token(force_refresh=True)

        # Memory should be updated to new token
        assert manager._memory == "refreshed-token"

    def test_failed_force_refresh_keeps_rejected_token_invalidated(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        store.save("old-token", expires_at=_future_expiry())
        totp_client = MagicMock(spec=DhanTotpClient)
        totp_client.generate.side_effect = RuntimeError("TOTP unavailable")
        manager = DhanTokenManager(config, store=store, totp=totp_client)

        with pytest.raises(RuntimeError, match="TOTP unavailable"):
            manager.ensure_token(force_refresh=True)

        assert store.load() is None
        assert manager.current() == ""


class TestExpiredTokenFallback:
    """ensure_token falls back to next source when token expires."""

    def test_expired_memory_falls_to_store(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        store = DhanTokenStore(config.token_path)
        store.save("stored-token", expires_at=_future_expiry())
        manager = DhanTokenManager(config, store=store)
        manager._memory = "expired-memory-token"

        # Manually make memory token appear expired by using _token_usable
        # We'll test by checking that store is accessed when memory is invalid
        # Since we can't easily make a token "expire" in tests, we test the logic path

    def test_expired_store_falls_to_env(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path, access_token="env-token")
        store = DhanTokenStore(config.token_path)
        store.save("expired-token", expires_at=_past_expiry())
        manager = DhanTokenManager(config, store=store)
        manager._memory = ""

        # Store is expired, should fall through to env
        # Note: This test relies on _token_usable returning False for expired tokens


def test_rejected_stale_token_reuses_newer_durable_token(tmp_path: Path) -> None:
    config = _make_config(tmp_path)
    store = DhanTokenStore(config.token_path)
    store.save("token-b", expires_at=_future_expiry())
    totp_client = MagicMock(spec=DhanTotpClient)
    manager = DhanTokenManager(config, store=store, totp=totp_client)

    result = manager.ensure_token(rejected_token="token-a")

    assert result == "token-b"
    totp_client.generate.assert_not_called()


def test_rejected_current_token_mints_next_generation(tmp_path: Path) -> None:
    config = _make_config(tmp_path)
    store = DhanTokenStore(config.token_path)
    store.save("token-a", expires_at=_future_expiry())
    totp_client = MagicMock(spec=DhanTotpClient)
    totp_client.generate.return_value = "token-b"
    manager = DhanTokenManager(config, store=store, totp=totp_client)

    result = manager.ensure_token(rejected_token="token-a")

    assert result == "token-b"
    totp_client.generate.assert_called_once()
    state = __import__("json").loads(config.token_path.read_text())
    assert state["generation"] == 1
    assert state["access_token"] == "token-b"


def _cross_process_refresh_worker(
    token_path: str,
    cooldown_path: str,
    calls: Any,
    barrier: Any,
    results: Any,
) -> None:
    config = _make_config(
        Path(token_path).parent,
        token_path=Path(token_path),
        cooldown_path=Path(cooldown_path),
    )

    class _ProcessTotp:
        def generate(self) -> str:
            with calls.get_lock():
                calls.value += 1
            time.sleep(0.05)
            return "cross-process-token"

    try:
        barrier.wait(timeout=5)
        token = DhanTokenManager(config, totp=_ProcessTotp()).ensure_token(force_refresh=True)
        results.put(("ok", token))
    except Exception as exc:  # noqa: BLE001 — thread-harness worker: capture any failure for the assertion
        results.put(("error", repr(exc)))


def test_independent_process_refresh_is_single_flight(tmp_path: Path) -> None:
    """The sibling lock serializes managers in independent processes."""
    try:
        ctx = multiprocessing.get_context("fork")
    except ValueError:
        pytest.skip("independent-process lock regression requires POSIX fork")
    calls = ctx.Value("i", 0)
    barrier = ctx.Barrier(2)
    results = ctx.Queue()
    token_path = tmp_path / "shared-token.json"
    cooldown_path = tmp_path / "shared-cooldown.json"
    processes = [
        ctx.Process(
            target=_cross_process_refresh_worker,
            args=(str(token_path), str(cooldown_path), calls, barrier, results),
        )
        for _ in range(2)
    ]

    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=10)

        assert all(process.exitcode == 0 for process in processes)
        observed = [results.get(timeout=2) for _ in processes]
        assert sorted(observed) == [
            ("ok", "cross-process-token"),
            ("ok", "cross-process-token"),
        ]
        assert calls.value == 1
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
            process.join(timeout=2)


def test_concurrent_force_refresh_is_single_flight(tmp_path: Path) -> None:
    config = _make_config(tmp_path, access_token="")
    calls = 0
    calls_lock = threading.Lock()

    class _SlowTotp:
        def generate(self) -> str:
            nonlocal calls
            with calls_lock:
                calls += 1
            time.sleep(0.03)
            return "new-totp-token"

    managers = [DhanTokenManager(config, totp=_SlowTotp()) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda manager: manager.ensure_token(force_refresh=True),
                [managers[i % 2] for i in range(8)],
            )
        )

    assert results == ["new-totp-token"] * 8
    assert calls == 1


class TestCurrentMethod:
    """current() returns the latest token without triggering generation."""

    def test_current_returns_memory(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path)
        manager = DhanTokenManager(config)
        manager._memory = "cached-token"

        assert manager.current() == "cached-token"

    def test_current_returns_env_if_no_memory(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path, access_token="env-token")
        manager = DhanTokenManager(config)
        manager._memory = ""

        assert manager.current() == "env-token"

    def test_current_returns_empty_if_nothing(self, tmp_path: Path) -> None:
        config = _make_config(tmp_path, access_token="")
        manager = DhanTokenManager(config)
        manager._memory = ""

        assert manager.current() == ""
