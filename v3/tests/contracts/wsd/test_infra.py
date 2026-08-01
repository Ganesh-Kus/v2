"""WS-D contract tests: event bus + message log (F23), guards (N4-N8), token lifecycle (N2/N3)."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest

from tradex_v3.infra.bus import EventBus
from tradex_v3.infra.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerOpenError,
    CircuitState,
)
from tradex_v3.infra.idempotency import IdempotencyGuard, MemoryIdempotencyGuard
from tradex_v3.infra.message_log import InMemoryMessageLog, MessageEnvelope, SQLiteMessageLog
from tradex_v3.infra.rate_limit import (
    MultiBucketRateLimiter,
    RateLimitConfig,
    RollingWindowCounter,
    TokenBucketRateLimiter,
)
from tradex_v3.infra.retry import RetryableHttpClient, RetryConfig, RetryExhaustedError, retryable
from tradex_v3.infra.streaming import ReconnectingStreamBackend
from tradex_v3.infra.token_lifecycle import TokenBroadcast, TokenRefreshScheduler


def _now() -> datetime:
    return datetime(2026, 7, 31, 10, 30, tzinfo=UTC)


# ---------------------------------------------------------------------------
# F23 — Event bus: subscribe/publish isolation + stop
# ---------------------------------------------------------------------------


def test_bus_subscribe_publish_delivery() -> None:
    bus = EventBus()
    received: list[object] = []
    bus.subscribe(int, received.append)
    bus.publish(42)
    assert received == [42]


def test_bus_handler_exception_does_not_break_other_subscribers() -> None:
    errors: list[BaseException] = []
    bus = EventBus(on_error=errors.append)
    received: list[int] = []
    bus.subscribe(int, received.append)
    bus.subscribe(int, lambda m: (_ for _ in ()).throw(ValueError("bad handler")))  # type: ignore[arg-type]
    bus.publish(7)
    assert received == [7]
    assert len(errors) == 1


def test_bus_unsubscribe_and_stop() -> None:
    bus = EventBus()
    received: list[object] = []
    sub = bus.subscribe(str, received.append)
    bus.publish("a")
    sub.cancel()
    bus.publish("b")
    assert received == ["a"]
    bus.stop()


# ---------------------------------------------------------------------------
# F23 — Message log: append/read/session/clear, envelope ordering
# ---------------------------------------------------------------------------


def test_in_memory_log_round_trip() -> None:
    log: object
    log = InMemoryMessageLog()
    log.append({"ts": "2026-07-01T10:00:00Z", "msg": 1})
    log.append({"ts": "2026-07-01T10:00:01Z", "msg": 2})
    entries = list(log.read())
    assert all(isinstance(e, MessageEnvelope) for e in entries)
    assert [e.message for e in entries] == [
        {"ts": "2026-07-01T10:00:00Z", "msg": 1},
        {"ts": "2026-07-01T10:00:01Z", "msg": 2},
    ]
    log.clear()
    assert list(log.read()) == []
    log.close()


def test_sqlite_log_session_and_close(tmp_path: pytest.TempPathFactory) -> None:
    log = SQLiteMessageLog(tmp_path / "messages.db")
    log.append({"session_id": "s1", "payload": 10})
    log.append({"session_id": "s1", "payload": 20})
    log.append({"session_id": "s2", "payload": 30})
    session = list(log.read_session("s1"))
    assert len(session) == 2
    log.close()
    log.close()  # idempotent


# ---------------------------------------------------------------------------
# N4 — Rate limiting
# ---------------------------------------------------------------------------


def test_token_bucket_acquire_and_refill() -> None:
    limiter = TokenBucketRateLimiter(RateLimitConfig(rate_per_second=10.0, capacity=2))
    assert limiter.acquire(2) is True
    assert limiter.acquire() is False  # bucket exhausted (capacity 2)
    time.sleep(0.25)  # refill window (real clock): ~2.5 tokens @ 10/s
    limiter._refill()
    assert limiter.acquire() is True


def test_token_bucket_cooldown_blocks() -> None:
    limiter = TokenBucketRateLimiter(RateLimitConfig(rate_per_second=100.0, capacity=100))
    limiter.trigger_cooldown()
    assert limiter.acquire() is False


def test_multi_bucket_resolves_categories() -> None:
    limiter = MultiBucketRateLimiter(
        default=RateLimitConfig(rate_per_second=5.0, capacity=5),
        buckets={"orders": RateLimitConfig(rate_per_second=1.0, capacity=1)},
    )
    assert limiter.acquire("orders") is True
    assert limiter.acquire("orders") is False
    assert limiter.acquire("market") is True  # default bucket


def test_rolling_window_counter() -> None:
    counter = RollingWindowCounter(max_requests=2, window_seconds=60.0)
    assert counter.acquire() is True
    assert counter.acquire() is True
    assert counter.acquire() is False


# ---------------------------------------------------------------------------
# N5 — Retry: safe-vs-write classification + backoff exhaustion
# ---------------------------------------------------------------------------


def test_retryable_classifies_methods() -> None:
    assert retryable("GET") is True
    assert retryable("HEAD") is True
    assert retryable("POST") is False  # writes are not auto-retried
    assert retryable("DELETE") is False


def test_retryable_http_client_retries_then_exhausts() -> None:
    calls: list[int] = []

    def _send(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(1)
        return 503, {"error": "unavailable"}

    client = RetryableHttpClient(
        RetryConfig(max_attempts=3, base_delay=0.0, max_delay=0.0, jitter=0.0),
        send=_send,
    )
    with pytest.raises(RetryExhaustedError):
        client.request("GET", "/orders")
    assert len(calls) == 3


def test_retryable_http_client_passes_through_success() -> None:
    def _send(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        return 200, {"ok": True}

    client = RetryableHttpClient(
        RetryConfig(max_attempts=3, base_delay=0.0, max_delay=0.0, jitter=0.0),
        send=_send,
    )
    status, body = client.request("GET", "/orders")
    assert status == 200
    assert body == {"ok": True}


# ---------------------------------------------------------------------------
# N6 — Circuit breaker
# ---------------------------------------------------------------------------


def test_circuit_breaker_opens_and_fails_fast() -> None:
    calls: list[int] = []

    def _send(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(1)
        return 500, {}

    breaker = CircuitBreaker(
        CircuitBreakerConfig(failure_threshold=2, cooldown_seconds=60.0),
        send=_send,
    )
    assert breaker.state is CircuitState.CLOSED
    breaker.request("GET", "/x")
    breaker.request("GET", "/x")
    assert breaker.state is CircuitState.OPEN
    with pytest.raises(CircuitBreakerOpenError):
        breaker.request("GET", "/x")
    assert len(calls) == 2  # no third attempt while OPEN


def test_circuit_breaker_recovers_on_success() -> None:
    responses = iter([500, 500, 200])

    def _send(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        return next(responses), {}

    breaker = CircuitBreaker(
        CircuitBreakerConfig(failure_threshold=2, cooldown_seconds=-1.0),
        send=_send,
    )
    breaker.request("GET", "/x")
    breaker.request("GET", "/x")
    assert breaker.state is CircuitState.OPEN
    breaker._maybe_reset()  # cooldown expired (negative cooldown)
    status, _ = breaker.request("GET", "/x")
    assert status == 200
    assert breaker.state is CircuitState.CLOSED


# ---------------------------------------------------------------------------
# N7 — Transport: auth-refresh-on-401 with a 401-once policy
# ---------------------------------------------------------------------------


def test_transport_refreshes_on_401_once() -> None:
    from tradex_v3.infra.transport import HttpTransport

    calls: list[str] = []
    tokens = iter(["stale", "fresh"])

    def _fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        headers = kwargs.get("headers", {})
        auth = (headers or {}).get("Authorization", "")
        calls.append(str(auth))
        return (401, {}) if auth == "stale" else (200, {"ok": True})

    rejected: list[str] = []
    transport = HttpTransport(
        fetch=_fetch,
        token_provider=lambda: next(tokens),
        on_auth_failure=lambda t: rejected.append(t),
    )
    status, body = transport.get("/orders")
    assert status == 200
    assert body == {"ok": True}
    assert calls == ["stale", "fresh"]  # exactly one retry (401-once)
    assert rejected == ["stale"]  # exact token used on the failed request


def test_transport_does_not_retry_on_success() -> None:
    from tradex_v3.infra.transport import HttpTransport

    calls: list[int] = []

    def _fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(1)
        return 200, {"ok": True}

    transport = HttpTransport(fetch=_fetch, token_provider=lambda: "t1")
    status, _ = transport.get("/orders")
    assert status == 200
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# N8 — Idempotency guard (D-18 shape, infra home)
# ---------------------------------------------------------------------------


def test_idempotency_guard_deduplicates_completed() -> None:
    from tradex_v3.domain import CorrelationId

    guard: IdempotencyGuard = MemoryIdempotencyGuard()
    corr = CorrelationId(value="dup-1")
    assert guard.check_and_reserve(corr) is None
    guard.record_result(corr, {"ok": True})
    prior = guard.check_and_reserve(corr)
    assert prior is not None and prior.result == {"ok": True}


# ---------------------------------------------------------------------------
# N2/N3 — Token lifecycle: broadcast isolation + generation-aware scheduler
# ---------------------------------------------------------------------------


def test_token_broadcast_receiver_isolation() -> None:
    broadcast = TokenBroadcast()
    seen: list[str] = []
    broadcast.register(seen.append)
    broadcast.register(lambda t: (_ for _ in ()).throw(RuntimeError("receiver bug")))
    assert broadcast.broadcast("new-token") == 2  # both receivers called
    assert seen == ["new-token"]


class _FakeManager:
    def __init__(self) -> None:
        self.token = "t0"
        self.mints = 0

    def ensure_token(
        self, *, force_refresh: bool = False, rejected_token: str | None = None
    ) -> str:
        self.mints += 1
        self.token = f"t{self.mints}"
        return self.token

    def current(self) -> str:
        return self.token


def test_token_scheduler_refresh_now() -> None:
    manager = _FakeManager()
    scheduler = TokenRefreshScheduler(manager, interval_seconds=3600.0)
    assert scheduler.refresh_now() is True
    assert manager.mints == 1
    scheduler.stop()
    assert scheduler.is_running() is False


def test_token_scheduler_start_stop() -> None:
    manager = _FakeManager()
    scheduler = TokenRefreshScheduler(manager, interval_seconds=3600.0)
    scheduler.start()
    assert scheduler.is_running() is True
    scheduler.stop()
    assert scheduler.is_running() is False


# ---------------------------------------------------------------------------
# F14 (WS-D part) — ReconnectingStreamBackend
# ---------------------------------------------------------------------------


def test_reconnecting_stream_backend_resubscribes() -> None:
    class _Backend:
        def __init__(self) -> None:
            self.subs: list[tuple[str, object]] = []
            self.closed = False

        def subscribe_quotes(self, instruments: object, handler: object) -> object:
            self.subs.append(("quotes", handler))
            return "sub-1"

        def unsubscribe(self, subscription: object) -> None:
            self.subs.pop(0)

        def close(self) -> None:
            self.closed = True

    inner = _Backend()
    wrapper = ReconnectingStreamBackend(inner)
    wrapper.subscribe_quotes(["RELIANCE"], lambda q: None)
    assert len(inner.subs) == 1
    wrapper.reconnect()
    assert len(inner.subs) == 1  # re-subscribed after reconnect
    wrapper.close()
    assert inner.closed is True
