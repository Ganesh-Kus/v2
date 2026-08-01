"""WS-K contract tests: UpstoxBroker satisfies BrokerAdapter + ExtensionAdapter truthfully (F20)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradex_v3.adapters.capabilities import upstox_capabilities
from tradex_v3.adapters.protocols import BrokerAdapter, ExtensionAdapter
from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.upstox import UpstoxBroker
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


def test_upstox_satisfies_broker_adapter_protocol() -> None:
    assert isinstance(UpstoxBroker(), BrokerAdapter)


def test_upstox_is_an_extension_adapter() -> None:
    # Upstox claims forever/slice per upstox_capabilities() (F20).
    assert isinstance(UpstoxBroker(), ExtensionAdapter)


def test_upstox_capabilities_are_truthful() -> None:
    broker = UpstoxBroker()
    assert broker.capabilities == upstox_capabilities()
    assert broker.capabilities.supports_forever_order is True
    assert broker.capabilities.supports_super_order is False
    assert broker.capabilities.supports_edis is False


def test_upstox_without_transport_is_loud() -> None:
    broker = UpstoxBroker()
    with pytest.raises(BrokerUnavailableError):
        broker.get_quote(_eq())
    with pytest.raises(BrokerUnavailableError):
        broker.submit_order(_request())
    with pytest.raises(BrokerUnavailableError):
        broker.get_portfolio()


def test_upstox_connect_requires_transport() -> None:
    broker = UpstoxBroker()
    with pytest.raises(BrokerUnavailableError):
        broker.connect()


def test_upstox_load_instruments_registers_universe() -> None:
    registry = InstrumentRegistry()
    broker = UpstoxBroker(registry=registry)
    broker.load_instruments()
    assert registry.resolve("NSE:RELIANCE") is not None
    assert registry.resolve("RELIANCE") is not None


def test_upstox_extension_methods_exist() -> None:
    broker = UpstoxBroker()
    for name in ("submit_forever_order", "submit_slice_order"):
        assert callable(getattr(broker, name))


def test_upstox_extension_methods_loud_without_transport() -> None:
    broker = UpstoxBroker()
    with pytest.raises(BrokerUnavailableError):
        broker.submit_forever_order(_request())
