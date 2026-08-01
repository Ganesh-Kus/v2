"""WS-J contract tests: DhanBroker satisfies BrokerAdapter + ExtensionAdapter truthfully (F19)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradex_v3.adapters.capabilities import dhan_capabilities
from tradex_v3.adapters.protocols import BrokerAdapter, ExtensionAdapter
from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.domain import Equity, OrderRequest, OrderSide, OrderType, Price, Quantity
from tradex_v3.domain.errors import BrokerUnavailableError


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request() -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
    )


def test_dhan_satisfies_broker_adapter_protocol() -> None:
    assert isinstance(DhanBroker(), BrokerAdapter)


def test_dhan_is_an_extension_adapter() -> None:
    # Dhan claims super/forever/slice/eDIS per dhan_capabilities() (F19).
    assert isinstance(DhanBroker(), ExtensionAdapter)


def test_dhan_capabilities_are_truthful() -> None:
    broker = DhanBroker()
    assert broker.capabilities == dhan_capabilities()
    assert broker.capabilities.supports_super_order is True
    assert broker.capabilities.supports_edis is True
    assert broker.capabilities.supports_kill_switch is True


def test_dhan_without_transport_is_loud() -> None:
    broker = DhanBroker()
    with pytest.raises(BrokerUnavailableError):
        broker.get_quote(_eq())
    with pytest.raises(BrokerUnavailableError):
        broker.submit_order(_request())
    with pytest.raises(BrokerUnavailableError):
        broker.get_positions()


def test_dhan_connect_requires_transport() -> None:
    broker = DhanBroker()
    with pytest.raises(BrokerUnavailableError):
        broker.connect()


def test_dhan_load_instruments_registers_universe() -> None:
    registry = InstrumentRegistry()
    broker = DhanBroker(registry=registry)
    broker.load_instruments()
    assert registry.resolve("NSE:RELIANCE") is not None
    assert registry.resolve("RELIANCE") is not None


def test_dhan_extension_methods_exist() -> None:
    broker = DhanBroker()
    for name in (
        "submit_super_order",
        "submit_forever_order",
        "submit_slice_order",
        "submit_edis",
    ):
        assert callable(getattr(broker, name))


def test_dhan_extension_methods_loud_without_transport() -> None:
    broker = DhanBroker()
    with pytest.raises(BrokerUnavailableError):
        broker.submit_super_order(_request())
