"""DhanWire advanced-method mapping tests (TDD phase 1).

Red-first: these tests describe missing wire mapping methods
that must be added to DhanWire before the adapter layer can be written.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import uuid4

from domain.commands import PlaceOrderCommand
from domain.enums import OrderSide, OrderType, ProductType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, OrderId, Price, Quantity
from plugins.brokers.dhan.wire import DhanWire


def _make_command(**overrides: Any) -> PlaceOrderCommand:
    defaults: dict[str, Any] = {
        "instrument_id": InstrumentId.equity("NSE", "RELIANCE"),
        "side": OrderSide.BUY,
        "order_type": OrderType.LIMIT,
        "quantity": Quantity(value=Decimal("100")),
        "price": Price(value=Decimal("2800")),
        "time_in_force": TimeInForce.DAY,
        "product_type": ProductType.INTRADAY,
        "correlation_id": CorrelationId(value=uuid4()),
    }
    defaults.update(overrides)
    return PlaceOrderCommand(**defaults)


class _FakeTransport:
    """Records calls; returns canned responses per path."""

    def __init__(self, responses: dict[str, Any]) -> None:
        self._responses = responses
        self.calls: list[tuple[str, str, dict]] = []

    def post(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("POST", path, kwargs))
        return self._responses.get(path, {})

    def get(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("GET", path, kwargs))
        return self._responses.get(path, {})

    def put(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("PUT", path, kwargs))
        return self._responses.get(path, {})

    def delete(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("DELETE", path, kwargs))
        return self._responses.get(path, {})


# ---------------------------------------------------------------------------
# modify_super_order
# ---------------------------------------------------------------------------


def test_to_modify_super_order_builds_payload() -> None:
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    payload = wire.to_modify_super_order(
        order_id="SO123",
        body={
            "instrument_id": iid,
            "transaction_type": "BUY",
            "quantity": 100,
            "price": 2800,
            "target_price": 2850,
            "stop_loss_price": 2750,
        },
    )
    assert payload["dhanClientId"] == "C1"
    assert payload["superOrderId"] == "SO123"
    assert payload["securityId"] == "2885"
    assert payload["transactionType"] == "BUY"
    assert payload["quantity"] == 100
    assert payload["price"] == 2800.0
    assert payload["targetPrice"] == 2850.0
    assert payload["stopLossPrice"] == 2750.0


def test_to_modify_super_order_rejects_non_instrument_id() -> None:
    wire = DhanWire(client_id="C1")
    try:
        wire.to_modify_super_order(order_id="SO123", body={"instrument_id": "not-an-iid"})
        assert False, "Expected TypeError"
    except TypeError:
        pass


# ---------------------------------------------------------------------------
# cancel_super_order
# ---------------------------------------------------------------------------


def test_to_cancel_super_order_builds_payload() -> None:
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    payload = wire.to_cancel_super_order(order_id="SO123", leg_name="ENTRY")
    assert payload["dhanClientId"] == "C1"
    assert payload["superOrderId"] == "SO123"
    assert payload["legName"] == "ENTRY"


def test_to_cancel_super_order_default_leg_name() -> None:
    wire = DhanWire(client_id="C1")
    payload = wire.to_cancel_super_order(order_id="SO123")
    assert payload["legName"] == "ENTRY"


# ---------------------------------------------------------------------------
# to_order_list_params
# ---------------------------------------------------------------------------


def test_to_order_list_params() -> None:
    wire = DhanWire(client_id="C1")
    params = wire.to_order_list_params(status="ALL", from_date="2026-07-01", to_date="2026-07-25")
    assert params["status"] == "ALL"
    assert params["fromDate"] == "2026-07-01"
    assert params["toDate"] == "2026-07-25"


def test_to_order_list_params_with_sector() -> None:
    wire = DhanWire(client_id="C1")
    params = wire.to_order_list_params(status="EXECUTED", sector="EQUITY")
    assert params["status"] == "EXECUTED"
    assert params["sector"] == "EQUITY"


# ---------------------------------------------------------------------------
# to_trade_history_params
# ---------------------------------------------------------------------------


def test_to_trade_history_params() -> None:
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    params = wire.to_trade_history_params(instrument_id=iid, from_date="2026-07-01", to_date="2026-07-25")
    assert "securityId" in params
    assert "fromDate" in params
    assert "toDate" in params
    assert params["fromDate"] == "2026-07-01"


# ---------------------------------------------------------------------------
# End-to-end via DhanOrdersAdapter
# ---------------------------------------------------------------------------


def test_modify_super_order_uses_correct_endpoint() -> None:
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    transport = _FakeTransport({"/super/orders/SO123": {"status": "modified"}})
    from plugins.brokers.dhan.adapters.orders import DhanOrdersAdapter
    adapter = DhanOrdersAdapter(transport, wire)
    body = {
        "instrument_id": iid,
        "transaction_type": "BUY",
        "quantity": 100,
        "price": 2800,
        "target_price": 2850,
        "stop_loss_price": 2750,
    }
    adapter.modify_super_order("SO123", body)
    assert any(c[1] == "/super/orders/SO123" for c in transport.calls)


def test_get_order_list_uses_correct_endpoint() -> None:
    wire = DhanWire(client_id="C1")
    transport = _FakeTransport({"/orders": {"data": []}})
    from plugins.brokers.dhan.adapters.orders import DhanOrdersAdapter
    adapter = DhanOrdersAdapter(transport, wire)
    result = adapter.get_order_list(status="ALL", from_date="2026-07-01", to_date="2026-07-25")
    assert any(c[1] == "/orders" for c in transport.calls)
    assert isinstance(result, list)


def test_get_trade_history_uses_correct_endpoint() -> None:
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    transport = _FakeTransport({"/trades": {"data": []}})
    from plugins.brokers.dhan.adapters.orders import DhanOrdersAdapter
    adapter = DhanOrdersAdapter(transport, wire)
    result = adapter.get_trade_history(instrument_id=iid, from_date="2026-07-01", to_date="2026-07-25")
    assert any(c[1] == "/trades" for c in transport.calls)
    assert isinstance(result, list)