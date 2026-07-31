"""P2: Dhan exit_all, pnl_exit, conditional triggers, price alerts.

FakeTransport TDD at the adapter level; gateway-level tests confirm mutators
are gated behind allow_live_orders (_require_live_orders), reads are not.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from plugins.brokers.dhan.adapters.orders import DhanOrdersAdapter
from plugins.brokers.dhan.adapters.portfolio import DhanPortfolioAdapter
from plugins.brokers.dhan.config import DhanConfig
from plugins.brokers.dhan.gateway import DhanGateway
from plugins.brokers.dhan.wire import DhanWire


class _FakeTransport:
    def __init__(self) -> None:
        self.last_path: str | None = None
        self.last_method: str = "GET"
        self.last_json: dict | None = None
        self._responses: dict[str, Any] = {}

    def set_response(self, path: str, response: Any) -> None:
        self._responses[path] = response

    def post(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "POST"
        self.last_path = path
        self.last_json = kwargs.get("json")
        return self._responses.get(path, {"data": {}})

    def get(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "GET"
        self.last_path = path
        return self._responses.get(path, {"data": []})

    def put(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "PUT"
        self.last_path = path
        self.last_json = kwargs.get("json")
        return self._responses.get(path, {"data": {}})

    def delete(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "DELETE"
        self.last_path = path
        return self._responses.get(path, {"status": "success"})


@pytest.fixture
def transport() -> _FakeTransport:
    return _FakeTransport()


@pytest.fixture
def orders_adapter(transport: _FakeTransport) -> DhanOrdersAdapter:
    return DhanOrdersAdapter(transport, DhanWire(client_id="C1"))


@pytest.fixture
def portfolio_adapter(transport: _FakeTransport) -> DhanPortfolioAdapter:
    return DhanPortfolioAdapter(transport, DhanWire(client_id="C1"))


def test_get_profile_calls_current_endpoint(transport, portfolio_adapter) -> None:
    transport.set_response("/profile", {"data": {"dhanClientId": "C1"}})
    result = portfolio_adapter.get_profile()
    assert result == {"dhanClientId": "C1"}
    assert transport.last_path == "/profile"
    assert transport.last_method == "GET"


# ── exit_all ─────────────────────────────────────────────────────────────


def test_get_forever_calls_current_endpoint(transport, orders_adapter) -> None:
    transport.set_response("/forever/orders", {"data": [{"orderId": "FO1"}]})
    result = orders_adapter.get_forever()
    assert result == [{"orderId": "FO1"}]
    assert transport.last_path == "/forever/orders"
    assert transport.last_method == "GET"


def test_exit_all_calls_correct_endpoint(transport, orders_adapter) -> None:
    transport.set_response("/exitall", {"data": {"positionsClosed": 2, "ordersCancelled": 1, "success": True}})
    result = orders_adapter.exit_all()
    assert transport.last_path == "/exitall"
    assert transport.last_method == "POST"
    assert result["success"] is True


# ── pnl_exit ─────────────────────────────────────────────────────────────


def test_configure_pnl_exit_requires_profit_or_loss(orders_adapter) -> None:
    with pytest.raises(ValueError, match="profit_value or loss_value"):
        orders_adapter.configure_pnl_exit()


def test_configure_pnl_exit_calls_correct_endpoint(transport, orders_adapter) -> None:
    transport.set_response("/pnlExit", {"data": {"pnlExitStatus": "ACTIVE"}})
    result = orders_adapter.configure_pnl_exit(profit_value=5000, loss_value=2000, product_types=["INTRADAY"])
    assert transport.last_path == "/pnlExit"
    assert transport.last_method == "POST"
    assert transport.last_json["profitValue"] == "5000"
    assert transport.last_json["lossValue"] == "2000"
    assert transport.last_json["productType"] == ["INTRADAY"]
    assert result["pnlExitStatus"] == "ACTIVE"


def test_stop_pnl_exit_calls_delete(transport, orders_adapter) -> None:
    transport.set_response("/pnlExit", {"data": {"pnlExitStatus": "INACTIVE"}})
    orders_adapter.stop_pnl_exit()
    assert transport.last_path == "/pnlExit"
    assert transport.last_method == "DELETE"


def test_get_pnl_exit_calls_get(transport, orders_adapter) -> None:
    transport.set_response("/pnlExit", {"data": {"pnlExitStatus": "ACTIVE"}})
    result = orders_adapter.get_pnl_exit()
    assert transport.last_path == "/pnlExit"
    assert transport.last_method == "GET"
    assert result["pnlExitStatus"] == "ACTIVE"


# ── conditional triggers ───────────────────────────────────────────────────


def test_place_conditional_trigger(transport, orders_adapter) -> None:
    transport.set_response("/alerts/orders", {"data": {"alertId": "A1"}})
    result = orders_adapter.place_conditional_trigger({"comparisonType": "PRICE_WITH_VALUE"})
    assert transport.last_path == "/alerts/orders"
    assert transport.last_method == "POST"
    assert result["alertId"] == "A1"


def test_modify_conditional_trigger(transport, orders_adapter) -> None:
    transport.set_response("/alerts/orders/A1", {"data": {"alertId": "A1"}})
    orders_adapter.modify_conditional_trigger("A1", {"comparingValue": 2600})
    assert transport.last_path == "/alerts/orders/A1"
    assert transport.last_method == "PUT"


def test_delete_conditional_trigger(transport, orders_adapter) -> None:
    transport.set_response("/alerts/orders/A1", {"status": "success"})
    assert orders_adapter.delete_conditional_trigger("A1") is True
    assert transport.last_path == "/alerts/orders/A1"
    assert transport.last_method == "DELETE"


def test_get_conditional_trigger(transport, orders_adapter) -> None:
    transport.set_response("/alerts/orders/A1", {"data": {"alertId": "A1"}})
    result = orders_adapter.get_conditional_trigger("A1")
    assert result["alertId"] == "A1"


def test_get_all_conditional_triggers(transport, orders_adapter) -> None:
    transport.set_response("/alerts/orders", {"data": [{"alertId": "A1"}, {"alertId": "A2"}]})
    result = orders_adapter.get_all_conditional_triggers()
    assert len(result) == 2


# ── price alerts ───────────────────────────────────────────────────────────


def test_place_alert(transport, orders_adapter) -> None:
    transport.set_response("/alerts", {"data": {"alertId": "AL1"}})
    result = orders_adapter.place_alert({"alertCondition": "LTP_CROSSES_ABOVE"})
    assert transport.last_path == "/alerts"
    assert transport.last_method == "POST"
    assert result["alertId"] == "AL1"


def test_get_alert(transport, orders_adapter) -> None:
    transport.set_response("/alerts/AL1", {"data": {"alertId": "AL1"}})
    result = orders_adapter.get_alert("AL1")
    assert result["alertId"] == "AL1"


def test_list_alerts_uses_conditional_trigger_endpoint(transport, orders_adapter) -> None:
    transport.set_response("/alerts/orders", {"data": [{"alertId": "AL1"}]})
    result = orders_adapter.list_alerts()
    assert len(result) == 1
    assert transport.last_path == "/alerts/orders"
    assert transport.last_method == "GET"


def test_delete_alert(transport, orders_adapter) -> None:
    transport.set_response("/alerts/AL1", {"status": "success"})
    assert orders_adapter.delete_alert("AL1") is True
    assert transport.last_path == "/alerts/AL1"
    assert transport.last_method == "DELETE"


# ── IP management ──────────────────────────────────────────────────────────


def test_set_ip_calls_correct_endpoint(transport, orders_adapter) -> None:
    transport.set_response("/ip", {"data": {"ipAddress": "1.2.3.4", "ipType": "PRIMARY"}})
    result = orders_adapter.set_ip("1.2.3.4", "PRIMARY")
    assert transport.last_path == "/ip"
    assert transport.last_method == "POST"
    assert transport.last_json == {"ipAddress": "1.2.3.4", "ipType": "PRIMARY"}
    assert result["ipAddress"] == "1.2.3.4"


def test_modify_ip_calls_correct_endpoint(transport, orders_adapter) -> None:
    transport.set_response("/ip", {"data": {"ipAddress": "5.6.7.8", "ipType": "SECONDARY"}})
    orders_adapter.modify_ip("5.6.7.8", "SECONDARY")
    assert transport.last_path == "/ip"
    assert transport.last_method == "PUT"


def test_get_ip_calls_correct_endpoint(transport, orders_adapter) -> None:
    transport.set_response(
        "/ip/getIP", {"data": [{"ipAddress": "1.2.3.4", "ipType": "PRIMARY", "status": "ACTIVE"}]}
    )
    result = orders_adapter.get_ip()
    assert transport.last_path == "/ip/getIP"
    assert transport.last_method == "GET"
    assert len(result) == 1


# ── Gateway: mutators gated, reads not ──────────────────────────────────────


def _make_gateway(*, allow_live_orders: bool) -> DhanGateway:
    gateway = DhanGateway(config=DhanConfig(allow_live_orders=allow_live_orders))
    mock_conn = MagicMock()
    mock_conn.config.allow_live_orders = allow_live_orders
    mock_conn.orders.exit_all.return_value = {"success": True}
    mock_conn.orders.configure_pnl_exit.return_value = {"pnlExitStatus": "ACTIVE"}
    mock_conn.orders.stop_pnl_exit.return_value = {"pnlExitStatus": "INACTIVE"}
    mock_conn.orders.get_pnl_exit.return_value = {"pnlExitStatus": "ACTIVE"}
    mock_conn.orders.place_conditional_trigger.return_value = {"alertId": "A1"}
    mock_conn.orders.modify_conditional_trigger.return_value = {"alertId": "A1"}
    mock_conn.orders.delete_conditional_trigger.return_value = True
    mock_conn.orders.get_conditional_trigger.return_value = {"alertId": "A1"}
    mock_conn.orders.get_all_conditional_triggers.return_value = []
    mock_conn.orders.place_alert.return_value = {"alertId": "AL1"}
    mock_conn.orders.get_alert.return_value = {"alertId": "AL1"}
    mock_conn.orders.list_alerts.return_value = []
    mock_conn.orders.delete_alert.return_value = True
    mock_conn.orders.set_ip.return_value = {"ipAddress": "1.2.3.4"}
    mock_conn.orders.modify_ip.return_value = {"ipAddress": "5.6.7.8"}
    mock_conn.orders.get_ip.return_value = []
    gateway.connection = mock_conn
    return gateway


@pytest.mark.parametrize(
    "method,args",
    [
        ("exit_all", ()),
        ("configure_pnl_exit", ()),
        ("stop_pnl_exit", ()),
        ("place_conditional_trigger", ({},)),
        ("modify_conditional_trigger", ("A1", {})),
        ("delete_conditional_trigger", ("A1",)),
        ("place_alert", ({},)),
        ("delete_alert", ("AL1",)),
        ("set_ip", ("1.2.3.4", "PRIMARY")),
        ("modify_ip", ("5.6.7.8", "SECONDARY")),
    ],
)
def test_mutators_raise_when_live_orders_disabled(method, args) -> None:
    gateway = _make_gateway(allow_live_orders=False)
    with pytest.raises(RuntimeError, match="Live orders disabled"):
        getattr(gateway, method)(*args)


def test_exit_all_delegates_when_enabled() -> None:
    gateway = _make_gateway(allow_live_orders=True)
    result = gateway.exit_all()
    gateway.connection.orders.exit_all.assert_called_once()
    assert result["success"] is True


@pytest.mark.parametrize(
    "method,args",
    [
        ("get_pnl_exit", ()),
        ("get_conditional_trigger", ("A1",)),
        ("get_all_conditional_triggers", ()),
        ("get_alert", ("AL1",)),
        ("list_alerts", ()),
        ("get_ip", ()),
    ],
)
def test_reads_work_when_live_orders_disabled(method, args) -> None:
    gateway = _make_gateway(allow_live_orders=False)
    # Must not raise — reads are not gated.
    getattr(gateway, method)(*args)
