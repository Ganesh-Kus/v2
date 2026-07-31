"""P2: Upstox cover order (client-side emulation) + exit_all-as-kill-switch.

Upstox has no native bracket/cover product and no dedicated /exitall
endpoint (unlike Dhan) — both are emulated client-side / via the real
kill-switch endpoint, never a fabricated REST path.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from domain.commands import PlaceOrderCommand
from domain.enums import OrderSide, OrderType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, Price, Quantity
from plugins.brokers.upstox.adapters.orders import UpstoxOrdersAdapter
from plugins.brokers.upstox.config import UpstoxConfig
from plugins.brokers.upstox.gateway import UpstoxGateway
from plugins.brokers.upstox.wire import UpstoxWire

_HFT = "https://api-hft.upstox.com/v3"


class _FakeTransport:
    def __init__(self) -> None:
        self.last_path: str | None = None
        self.last_method: str = "GET"
        self.last_json: dict | None = None
        self._responses: dict[str, Any] = {}

    def set_response(self, path: str, response: Any) -> None:
        self._responses[path] = response

    def get(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "GET"
        self.last_path = path
        return self._responses.get(path, {})

    def post(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "POST"
        self.last_path = path
        self.last_json = kwargs.get("json")
        return self._responses.get(path, {})

    def put(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "PUT"
        self.last_path = path
        self.last_json = kwargs.get("json")
        return self._responses.get(path, {})

    def delete(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "DELETE"
        self.last_path = path
        return self._responses.get(path, {})


@pytest.fixture
def transport() -> _FakeTransport:
    return _FakeTransport()


@pytest.fixture
def wire() -> UpstoxWire:
    w = UpstoxWire()
    w.register_key(InstrumentId.equity("NSE", "RELIANCE"), "NSE_EQ|INE002A01018")
    return w


@pytest.fixture
def orders_adapter(transport: _FakeTransport, wire: UpstoxWire) -> UpstoxOrdersAdapter:
    return UpstoxOrdersAdapter(transport, wire, config=UpstoxConfig())


def _command(**overrides: Any) -> PlaceOrderCommand:
    defaults: dict[str, Any] = {
        "instrument_id": InstrumentId.equity("NSE", "RELIANCE"),
        "side": OrderSide.BUY,
        "order_type": OrderType.LIMIT,
        "quantity": Quantity(value=Decimal("10")),
        "price": Price(value=Decimal("2500.0")),
        "time_in_force": TimeInForce.DAY,
        "correlation_id": CorrelationId(value=uuid4()),
    }
    defaults.update(overrides)
    return PlaceOrderCommand(**defaults)


# ── exit_all ─────────────────────────────────────────────────────────────


def test_exit_all_hits_kill_switch_with_all_segment(transport, orders_adapter) -> None:
    transport.set_response("/user/kill-switch", {"status": "success"})
    result = orders_adapter.exit_all()
    assert transport.last_path == "/user/kill-switch"
    assert transport.last_method == "PUT"
    assert transport.last_json == {"kill_switch_status": [{"segment": "ALL", "status": "DEACTIVATE"}]}
    assert result["success"] is True
    assert result["positions_closed"] == 0
    assert result["orders_cancelled"] == 0


# ── Cover order (client-side emulation) ─────────────────────────────────


def test_place_cover_order_attaches_stop_loss_trigger(transport, orders_adapter) -> None:
    transport.set_response(f"{_HFT}/order/place", {"data": {"order_id": "CO1"}})
    command = _command(trigger_price=None)
    stop_loss = Price(value=Decimal("2450.0"))
    order_id = orders_adapter.place_cover_order(command, stop_loss_price=stop_loss)
    assert order_id.value == "CO1"
    assert transport.last_path == f"{_HFT}/order/place"
    assert transport.last_json["trigger_price"] == 2450.0


def test_place_cover_order_keeps_existing_trigger_price(transport, orders_adapter) -> None:
    transport.set_response(f"{_HFT}/order/place", {"data": {"order_id": "CO2"}})
    command = _command(trigger_price=Price(value=Decimal("2440.0")))
    orders_adapter.place_cover_order(command, stop_loss_price=Price(value=Decimal("2450.0")))
    assert transport.last_json["trigger_price"] == 2440.0


def test_exit_cover_order_cancels(transport, orders_adapter) -> None:
    from domain.value_objects import OrderId

    transport.set_response(f"{_HFT}/order/cancel", {})
    orders_adapter.exit_cover_order(OrderId(value="CO1"))
    assert transport.last_path == f"{_HFT}/order/cancel"
    assert transport.last_method == "DELETE"


# ── Static IP management ─────────────────────────────────────────────────


def test_get_static_ip_calls_correct_endpoint(transport, orders_adapter) -> None:
    transport.set_response("/user/ip", {"data": {"ip": "1.2.3.4"}})
    result = orders_adapter.get_static_ip()
    assert transport.last_path == "/user/ip"
    assert transport.last_method == "GET"
    assert result["data"]["ip"] == "1.2.3.4"


def test_set_static_ip_calls_correct_endpoint(transport, orders_adapter) -> None:
    transport.set_response("/user/ip", {"status": "success"})
    orders_adapter.set_static_ip("1.2.3.4", "5.6.7.8")
    assert transport.last_path == "/user/ip"
    assert transport.last_method == "PUT"
    assert transport.last_json == {"ip": "1.2.3.4", "secondary_ip": "5.6.7.8"}


def test_set_static_ip_omits_secondary_when_absent(transport, orders_adapter) -> None:
    transport.set_response("/user/ip", {"status": "success"})
    orders_adapter.set_static_ip("1.2.3.4")
    assert transport.last_json == {"ip": "1.2.3.4"}


# ── Gateway: mutators gated, exit_cover_order (cancel) not ──────────────


def _make_gateway(*, allow_live_orders: bool) -> UpstoxGateway:
    gateway = UpstoxGateway(config=UpstoxConfig(allow_live_orders=allow_live_orders))
    mock_conn = MagicMock()
    mock_conn.config.allow_live_orders = allow_live_orders
    mock_conn.orders.exit_all.return_value = {"success": True}
    mock_conn.orders.place_cover_order.return_value = "fake-order-id"
    gateway.connection = mock_conn
    return gateway


def test_exit_all_raises_when_live_orders_disabled() -> None:
    gateway = _make_gateway(allow_live_orders=False)
    with pytest.raises(RuntimeError, match="Live orders disabled"):
        gateway.exit_all()


def test_exit_all_delegates_when_enabled() -> None:
    gateway = _make_gateway(allow_live_orders=True)
    result = gateway.exit_all()
    gateway.connection.orders.exit_all.assert_called_once()
    assert result["success"] is True


def test_place_cover_order_raises_when_live_orders_disabled() -> None:
    gateway = _make_gateway(allow_live_orders=False)
    with pytest.raises(RuntimeError, match="Live orders disabled"):
        gateway.place_cover_order(_command(), stop_loss_price=Price(value=Decimal("2450.0")))


def test_place_cover_order_delegates_when_enabled() -> None:
    gateway = _make_gateway(allow_live_orders=True)
    command = _command()
    stop_loss = Price(value=Decimal("2450.0"))
    result = gateway.place_cover_order(command, stop_loss_price=stop_loss)
    gateway.connection.orders.place_cover_order.assert_called_once_with(
        command, stop_loss_price=stop_loss
    )
    assert result == "fake-order-id"


def test_exit_cover_order_not_gated() -> None:
    from domain.value_objects import OrderId

    gateway = _make_gateway(allow_live_orders=False)
    gateway.exit_cover_order(OrderId(value="CO1"))  # must not raise
    gateway.connection.orders.exit_cover_order.assert_called_once()


def test_set_static_ip_raises_when_live_orders_disabled() -> None:
    gateway = _make_gateway(allow_live_orders=False)
    with pytest.raises(RuntimeError, match="Live orders disabled"):
        gateway.set_static_ip("1.2.3.4")


def test_set_static_ip_delegates_when_enabled() -> None:
    gateway = _make_gateway(allow_live_orders=True)
    gateway.connection.orders.set_static_ip.return_value = {"status": "success"}
    result = gateway.set_static_ip("1.2.3.4", "5.6.7.8")
    gateway.connection.orders.set_static_ip.assert_called_once_with("1.2.3.4", "5.6.7.8")
    assert result["status"] == "success"


def test_get_static_ip_not_gated() -> None:
    gateway = _make_gateway(allow_live_orders=False)
    gateway.connection.orders.get_static_ip.return_value = {"data": {"ip": "1.2.3.4"}}
    result = gateway.get_static_ip()  # must not raise
    gateway.connection.orders.get_static_ip.assert_called_once()
    assert result["data"]["ip"] == "1.2.3.4"
