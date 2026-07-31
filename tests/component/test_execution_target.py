"""Environment → FillSource + Clock matrix (composition-root resolution)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from application.execution.fill_sources import (
    BrokerFillSource,
    PaperFillSource,
    ReplayFillSource,
    SimulatedFillSource,
)
from config.schema import Environment
from domain.commands import PlaceOrderCommand
from domain.enums import OrderSide, OrderStatus, OrderType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, Price, Quantity
from infrastructure.clock import FakeClock, SystemClock
from runtime.execution_target import resolve_clock, resolve_fill_source

_MATRIX = [
    (Environment.REPLAY, ReplayFillSource, FakeClock),
    (Environment.BACKTEST, SimulatedFillSource, FakeClock),
    (Environment.PAPER, PaperFillSource, SystemClock),
    (Environment.LIVE, BrokerFillSource, SystemClock),
]


@pytest.mark.parametrize(("env", "fill_cls", "clock_cls"), _MATRIX)
def test_resolve_fill_source_and_clock_matrix(
    env: Environment, fill_cls: type, clock_cls: type
) -> None:
    fill = resolve_fill_source(env)
    clock = resolve_clock(env)
    assert isinstance(fill, fill_cls)
    assert isinstance(clock, clock_cls)


def test_live_uses_broker_adapter_when_provided() -> None:
    adapter = object()
    fill = resolve_fill_source(Environment.LIVE, broker_adapter=adapter)
    assert isinstance(fill, BrokerFillSource)
    assert fill._adapter is adapter  # noqa: SLF001


def test_paper_ignores_broker_adapter_on_submit() -> None:
    class LiveGateway:
        def __init__(self) -> None:
            self.calls = 0

        def place_order(self, command):
            self.calls += 1
            raise AssertionError("paper fill must not call a live gateway")

    gateway = LiveGateway()
    fill = resolve_fill_source(Environment.PAPER, broker_adapter=gateway)
    command = PlaceOrderCommand(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("1")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        correlation_id=CorrelationId(value=uuid4()),
    )
    order = fill.submit(command)
    assert order.status is OrderStatus.FILLED
    assert gateway.calls == 0
