"""HealthCheck implementations — MessageBus/Cache/Clock/Aggregate."""

from __future__ import annotations

from application.oms.trading_cache import TradingCache
from domain.enums import ComponentState
from infrastructure.clock import FakeClock, SystemClock
from infrastructure.message_bus.bus import MessageBus
from infrastructure.observability.health import ComponentHealth
from infrastructure.observability.health_checks import (
    AggregateHealthCheck,
    CacheHealthCheck,
    ClockHealthCheck,
    MessageBusHealthCheck,
)

# ---------------------------------------------------------------------------
# MessageBusHealthCheck
# ---------------------------------------------------------------------------


def test_message_bus_health_running_under_threshold() -> None:
    bus = MessageBus(max_queue_size=10)
    health = MessageBusHealthCheck(bus).check()
    assert health.state == ComponentState.RUNNING
    assert health.metrics["queue_depth"] == 0
    assert health.metrics["max_queue_size"] == 10


def test_message_bus_health_error_over_threshold() -> None:
    bus = MessageBus(max_queue_size=10)
    bus._inflight = 9  # 90% > 80% warn threshold
    health = MessageBusHealthCheck(bus).check()
    assert health.state == ComponentState.ERROR


def test_message_bus_health_custom_threshold() -> None:
    bus = MessageBus(max_queue_size=10)
    bus._inflight = 5
    assert MessageBusHealthCheck(bus, warn_threshold=0.4).check().state == ComponentState.ERROR
    assert MessageBusHealthCheck(bus, warn_threshold=0.6).check().state == ComponentState.RUNNING


# ---------------------------------------------------------------------------
# CacheHealthCheck
# ---------------------------------------------------------------------------


def test_cache_health_running_when_empty() -> None:
    cache = TradingCache()
    health = CacheHealthCheck(cache).check()
    assert health.state == ComponentState.RUNNING
    assert health.metrics == {"orders": 0, "positions": 0, "quotes": 0}


# ---------------------------------------------------------------------------
# ClockHealthCheck
# ---------------------------------------------------------------------------


def test_clock_health_running_for_system_clock() -> None:
    health = ClockHealthCheck(SystemClock()).check()
    assert health.state == ComponentState.RUNNING


def test_clock_health_running_for_fake_clock() -> None:
    health = ClockHealthCheck(FakeClock()).check()
    assert health.state == ComponentState.RUNNING


def test_clock_health_error_when_now_raises() -> None:
    class BrokenClock:
        def now(self) -> None:
            raise RuntimeError("ntp unreachable")

        def advance(self, delta: object) -> None:
            raise NotImplementedError

    health = ClockHealthCheck(BrokenClock()).check()  # type: ignore[arg-type]
    assert health.state == ComponentState.ERROR
    assert health.last_error == "ntp unreachable"


# ---------------------------------------------------------------------------
# AggregateHealthCheck
# ---------------------------------------------------------------------------


class _Stub:
    def __init__(self, state: ComponentState) -> None:
        self._state = state

    def check(self) -> ComponentHealth:
        return ComponentHealth(component_id=f"stub-{self._state}", state=self._state)


def test_aggregate_picks_worst_state() -> None:
    agg = AggregateHealthCheck([_Stub(ComponentState.RUNNING), _Stub(ComponentState.ERROR)])
    result = agg.check()
    assert result.state == ComponentState.ERROR
    assert len(result.metrics["components"]) == 2


def test_aggregate_all_running_is_running() -> None:
    agg = AggregateHealthCheck([_Stub(ComponentState.RUNNING), _Stub(ComponentState.RUNNING)])
    assert agg.check().state == ComponentState.RUNNING


def test_aggregate_empty_defaults_to_running() -> None:
    assert AggregateHealthCheck([]).check().state == ComponentState.RUNNING


def test_aggregate_stopped_outranks_uninitialized() -> None:
    agg = AggregateHealthCheck([_Stub(ComponentState.UNINITIALIZED), _Stub(ComponentState.STOPPED)])
    assert agg.check().state == ComponentState.STOPPED


def test_aggregate_of_real_checks() -> None:
    bus = MessageBus(max_queue_size=10)
    bus._inflight = 9
    agg = AggregateHealthCheck(
        [MessageBusHealthCheck(bus), CacheHealthCheck(TradingCache()), ClockHealthCheck(FakeClock())]
    )
    result = agg.check()
    assert result.state == ComponentState.ERROR
    assert set(result.metrics["components"]) == {"message_bus", "trading_cache", "clock"}
