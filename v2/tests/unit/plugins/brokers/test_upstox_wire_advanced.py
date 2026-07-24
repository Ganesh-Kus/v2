"""UpstoxWire advanced-method mapping tests (TDD phase 1).

Red-first: these tests describe missing wire mapping methods
that must be added to UpstoxWire before the adapter layer can be written.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import uuid4

from domain.commands import PlaceOrderCommand
from domain.enums import OrderSide, OrderType, ProductType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, OrderId, Price, Quantity
from plugins.brokers.upstox.wire import UpstoxWire


def _make_command(**overrides: Any) -> PlaceOrderCommand:
    defaults: dict[str, Any] = {
        "instrument_id": InstrumentId.equity("NSE", "RELIANCE"),
        "side": OrderSide.BUY,
        "order_type": OrderType.LIMIT,
        "quantity": Quantity(value=Decimal("100")),
        "price": Price(value=Decimal("2800")),
        "time_in_force": TimeInForce.DAY,
        "product_type": ProductType.INTRADAY,
        "correlation_id": None,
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
# to_order_list_params
# ---------------------------------------------------------------------------


def test_to_order_list_params() -> None:
    wire = UpstoxWire()
    params = wire.to_order_list_params(status="ALL", from_date="2026-07-01", to_date="2026-07-25")
    assert params["status"] == "ALL"
    assert params["from_date"] == "2026-07-01"
    assert params["to_date"] == "2026-07-25"


def test_to_order_list_params_with_filters() -> None:
    wire = UpstoxWire()
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_key(iid, "NSE_EQ|INE002A01018", symbol="RELIANCE", exchange="NSE")
    params = wire.to_order_list_params(
        status="EXECUTED",
        instrument_id=iid,
        from_date="2026-07-01",
    )
    assert params["status"] == "EXECUTED"
    assert "tradingsymbol" in params


# ---------------------------------------------------------------------------
# to_trade_history_params
# ---------------------------------------------------------------------------


def test_to_trade_history_params() -> None:
    wire = UpstoxWire()
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_key(iid, "NSE_EQ|INE002A01018", symbol="RELIANCE", exchange="NSE")
    params = wire.to_trade_history_params(instrument_id=iid, from_date="2026-07-01", to_date="2026-07-25")
    assert "tradingsymbol" in params
    assert "from_date" in params
    assert "to_date" in params


# ---------------------------------------------------------------------------
# to_ledger_params
# ---------------------------------------------------------------------------


def test_to_ledger_params() -> None:
    wire = UpstoxWire()
    params = wire.to_ledger_params(from_date="2026-07-01", to_date="2026-07-25")
    assert "from_date" in params
    assert "to_date" in params


# ---------------------------------------------------------------------------
# to_margin_calculator_params
# ---------------------------------------------------------------------------


def test_to_margin_calculator_params() -> None:
    wire = UpstoxWire()
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_key(iid, "NSE_EQ|INE002A01018", symbol="RELIANCE", exchange="NSE")
    params = wire.to_margin_calculator_params(
        instrument_id=iid,
        transaction_type="BUY",
        quantity=100,
        price=2800,
        product_type="I",
    )
    assert "instrument_token" in params
    assert params["transaction_type"] == "BUY"
    assert params["quantity"] == 100


# ---------------------------------------------------------------------------
# to_convert_position_params
# ---------------------------------------------------------------------------


def test_to_convert_position_params() -> None:
    wire = UpstoxWire()
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_key(iid, "NSE_EQ|INE002A01018", symbol="RELIANCE", exchange="NSE")
    params = wire.to_convert_position_params(
        instrument_id=iid,
        from_product="I",
        to_product="D",
        quantity=100,
    )
    assert "instrument_token" in params
    assert params["from_product"] == "I"
    assert params["to_product"] == "D"
    assert params["quantity"] == 100


# ---------------------------------------------------------------------------
# to_order_by_correlation_id_params
# ---------------------------------------------------------------------------


def test_to_order_by_correlation_id_params() -> None:
    wire = UpstoxWire()
    params = wire.to_order_by_correlation_id_params(correlation_id="cid-123")
    assert "tag" in params or "correlation_id" in params


# ---------------------------------------------------------------------------
# End-to-end via UpstoxOrdersAdapter
# ---------------------------------------------------------------------------


def test_order_list_uses_correct_endpoint() -> None:
    wire = UpstoxWire()
    transport = _FakeTransport({"/order/retrieve-all": {"data": []}})
    from plugins.brokers.upstox.adapters.orders import UpstoxOrdersAdapter
    adapter = UpstoxOrdersAdapter(transport, wire)
    result = adapter.get_order_list(status="ALL")
    assert any(c[1] == "/order/retrieve-all" for c in transport.calls)
    assert isinstance(result, list)


def test_trade_history_uses_correct_endpoint() -> None:
    wire = UpstoxWire()
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_key(iid, "NSE_EQ|INE002A01018", symbol="RELIANCE", exchange="NSE")
    transport = _FakeTransport({"/order/history": {"data": []}})
    from plugins.brokers.upstox.adapters.orders import UpstoxOrdersAdapter
    adapter = UpstoxOrdersAdapter(transport, wire)
    result = adapter.get_trade_history(instrument_id=iid, from_date="2026-07-01", to_date="2026-07-25")
    assert any(c[1] == "/order/history" for c in transport.calls)
    assert isinstance(result, list)


def test_ledger_uses_correct_endpoint() -> None:
    wire = UpstoxWire()
    transport = _FakeTransport({"/ledger": {"data": []}})
    from plugins.brokers.upstox.adapters.portfolio import UpstoxPortfolioAdapter
    adapter = UpstoxPortfolioAdapter(transport, wire)
    result = adapter.get_ledger(from_date="2026-07-01", to_date="2026-07-25")
    assert any(c[1] == "/ledger" for c in transport.calls)
    assert isinstance(result, list)