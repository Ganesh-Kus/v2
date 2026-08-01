"""Infra streaming + health + volatility branch contract tests (F14, N11, FDS §5).

Closes the gaps in ``infra/streaming.py`` (was 79%), ``runtime/health.py``
(was 85%), and ``analytics/volatility.py`` (was 73%): streaming re-subscribe
for orders/positions kinds, unsubscribe removal, multi-kind reconnect and the
stale-handle suppress branch; health stopped-bus ERROR, cache snapshot counts,
clock-error branch, empty-aggregate RUNNING and ``is_ready()``; volatility
single-point guards.
"""

from __future__ import annotations

from tradex_v3.analytics.volatility import realized_vol
from tradex_v3.infra.bus import EventBus
from tradex_v3.infra.streaming import ReconnectingStreamBackend
from tradex_v3.runtime.health import (
    AggregateHealthCheck,
    CacheHealthCheck,
    ClockHealthCheck,
    ComponentHealth,
    ComponentState,
    MessageBusHealthCheck,
)

# ---------------------------------------------------------------------------
# ReconnectingStreamBackend (F14) — all kinds + unsubscribe + stale handles
# ---------------------------------------------------------------------------


class _Backend:
    def __init__(self) -> None:
        self.subs: list[tuple[str, object]] = []
        self.unsubscribed: list[object] = []

    def subscribe_quotes(self, instruments: object, handler: object) -> object:
        self.subs.append(("quotes", handler))
        return "q-1"

    def subscribe_orders(self, handler: object) -> object:
        self.subs.append(("orders", handler))
        return "o-1"

    def subscribe_positions(self, handler: object) -> object:
        self.subs.append(("positions", handler))
        return "p-1"

    def unsubscribe(self, subscription: object) -> None:
        self.unsubscribed.append(subscription)

    def close(self) -> None: ...


def test_reconnect_restores_all_subscription_kinds() -> None:
    inner = _Backend()
    wrapper = ReconnectingStreamBackend(inner)
    wrapper.subscribe_quotes(["RELIANCE"], lambda q: None)
    wrapper.subscribe_orders(lambda o: None)
    wrapper.subscribe_positions(lambda p: None)
    assert len(inner.subs) == 3

    wrapper.reconnect()
    # 3 stale unsubscribes + 3 fresh subscribes.
    assert len(inner.unsubscribed) == 3
    assert len(inner.subs) == 6
    assert [kind for kind, _ in inner.subs] == [
        "quotes",
        "orders",
        "positions",
        "quotes",
        "orders",
        "positions",
    ]


def test_unsubscribe_removes_from_active_reconnect_pool() -> None:
    inner = _Backend()
    wrapper = ReconnectingStreamBackend(inner)
    sub = wrapper.subscribe_quotes(["RELIANCE"], lambda q: None)
    wrapper.subscribe_orders(lambda o: None)
    wrapper.unsubscribe(sub)
    assert len(inner.unsubscribed) == 1

    wrapper.reconnect()
    # The cancelled quotes subscription is NOT re-subscribed; only orders gets a
    # fresh handle (initial quotes/orders rows remain in the backend's list).
    assert [kind for kind, _ in inner.subs] == ["quotes", "orders", "orders"]


def test_reconnect_suppresses_stale_handle_errors() -> None:
    class _FussyBackend:
        def __init__(self) -> None:
            self.subs: list[object] = []

        def subscribe_quotes(self, instruments: object, handler: object) -> object:
            self.subs.append(("quotes", handler))
            return "q-1"

        def subscribe_orders(self, handler: object) -> object:
            self.subs.append(("orders", handler))
            return "o-1"

        def unsubscribe(self, subscription: object) -> None:
            raise RuntimeError("stale handle")  # must not block reconnect

    inner = _FussyBackend()
    wrapper = ReconnectingStreamBackend(inner)
    wrapper.subscribe_quotes(["RELIANCE"], lambda q: None)
    wrapper.subscribe_orders(lambda o: None)
    wrapper.reconnect()  # stale unsubscribes raise; fresh subscribes still happen
    assert len(inner.subs) == 4


# ---------------------------------------------------------------------------
# Health checks (N11) — remaining branches
# ---------------------------------------------------------------------------


def test_message_bus_health_stopped_is_error() -> None:
    bus = EventBus()
    bus.stop()
    result = MessageBusHealthCheck(bus).check()
    assert result.state is ComponentState.ERROR
    assert result.details == {"stopped": True}


def test_message_bus_health_running_details() -> None:
    result = MessageBusHealthCheck(EventBus()).check()
    assert result.state is ComponentState.RUNNING
    assert result.details == {"stopped": False}


class _Cache:
    def __init__(self) -> None:
        self._snapshot = {"orders": {"o-1": object()}, "positions": {"p-1": object()}}

    def snapshot(self) -> dict[str, dict]:
        return self._snapshot


def test_cache_health_counts_snapshot() -> None:
    result = CacheHealthCheck(_Cache()).check()
    assert result.state is ComponentState.RUNNING
    assert result.details == {"orders": 1, "positions": 1}


def test_clock_health_error_branch() -> None:
    class _BrokenClock:
        def now(self) -> object:
            raise RuntimeError("clock down")

    result = ClockHealthCheck(_BrokenClock()).check()
    assert result.state is ComponentState.ERROR
    assert "clock down" in result.details["error"]


def test_aggregate_empty_checks_is_running() -> None:
    result = AggregateHealthCheck([]).check()
    assert result.state is ComponentState.RUNNING
    assert result.component_id == "aggregate"


def test_aggregate_is_ready_true_and_false() -> None:
    class _Running:
        def check(self) -> ComponentHealth:
            return ComponentHealth(component_id="c", state=ComponentState.RUNNING)

    class _Error:
        def check(self) -> ComponentHealth:
            return ComponentHealth(component_id="c", state=ComponentState.ERROR)

    assert AggregateHealthCheck([_Running()]).is_ready() is True
    assert AggregateHealthCheck([_Error()]).is_ready() is False


# ---------------------------------------------------------------------------
# Realized volatility (FDS §5) — short-series guards
# ---------------------------------------------------------------------------


def test_realized_vol_single_point_is_zero() -> None:
    assert realized_vol([100.0]) == 0.0


def test_realized_vol_two_points_is_zero() -> None:
    # One log return -> stdev is undefined; guard returns 0.0.
    assert realized_vol([100.0, 101.0]) == 0.0
