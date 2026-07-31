"""TDD suite for Dhan gateway feature parity — options, advanced orders, safety, portfolio, hardening."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
import uuid

import pytest

from shared.errors import MappingError

from domain.value_objects import InstrumentId
from plugins.brokers.common.rate_limit import DHAN_RATE_LIMITS
from plugins.brokers.dhan.adapters.options import DhanOptionsAdapter
from plugins.brokers.dhan.adapters.orders import DhanOrdersAdapter
from plugins.brokers.dhan.adapters.portfolio import DhanPortfolioAdapter
from plugins.brokers.dhan.gateway import DhanGateway
from plugins.brokers.dhan.wire import DhanWire


class _FakeTransport:
    """Minimal transport double that records calls and returns canned responses."""

    def __init__(self) -> None:
        self.last_path: str | None = None
        self.last_json: dict | None = None
        self.last_method: str = "GET"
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
        return self._responses.get(path, {"data": {}})

    def delete(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "DELETE"
        self.last_path = path
        return self._responses.get(path, {"status": "success"})


@pytest.fixture
def transport() -> _FakeTransport:
    return _FakeTransport()


@pytest.fixture
def wire() -> DhanWire:
    return DhanWire(client_id="C1")


@pytest.fixture
def options_adapter(transport: _FakeTransport, wire: DhanWire) -> DhanOptionsAdapter:
    return DhanOptionsAdapter(transport, wire)


@pytest.fixture
def orders_adapter(transport: _FakeTransport, wire: DhanWire) -> DhanOrdersAdapter:
    return DhanOrdersAdapter(transport, wire)


@pytest.fixture
def portfolio_adapter(transport: _FakeTransport, wire: DhanWire) -> DhanPortfolioAdapter:
    return DhanPortfolioAdapter(transport, wire)


@pytest.fixture
def nifty_index(wire: DhanWire) -> InstrumentId:
    iid = InstrumentId.index("NSE", "NIFTY")
    wire.register_security(iid, "13", symbol="NIFTY", exchange="NSE", instrument_type="INDEX", underlying="NIFTY")
    return iid


@pytest.fixture
def reliance_equity(wire: DhanWire) -> InstrumentId:
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    return iid


# ── Options adapter ──────────────────────────────────────

class TestOptionsExpiries:
    def test_get_expiries_posts_to_expirylist(self, transport, options_adapter, nifty_index):
        transport.set_response("/optionchain/expirylist", {"data": {"expiryList": ["2026-07-30", "2026-08-06"]}})
        expiries = options_adapter.get_expiries(nifty_index)
        assert transport.last_path == "/optionchain/expirylist"
        assert expiries == ["2026-07-30", "2026-08-06"]

    def test_get_expiries_uses_expiries_key(self, transport, options_adapter, nifty_index):
        transport.set_response("/optionchain/expirylist", {"data": {"expiries": ["2026-09-30"]}})
        assert options_adapter.get_expiries(nifty_index) == ["2026-09-30"]

    def test_get_expiries_accepts_list_payload(self, transport, options_adapter, nifty_index):
        transport.set_response("/optionchain/expirylist", ["2026-10-30"])
        assert options_adapter.get_expiries(nifty_index) == ["2026-10-30"]

    def test_get_expiries_returns_empty_on_missing_data(self, transport, options_adapter, nifty_index):
        transport.set_response("/optionchain/expirylist", {})
        assert options_adapter.get_expiries(nifty_index) == []

    def test_get_expiries_raises_for_unregistered(self, transport, options_adapter):
        # Equity always has .underlying (= symbol). Unregistered instruments
        # fail at wire.security_id lookup instead.
        unregistered = InstrumentId.equity("NSE", "UNKNOWNXYZ")
        with pytest.raises((MappingError, KeyError)):
            options_adapter.get_expiries(unregistered)


class TestOptionsChain:
    def test_get_option_chain(self, transport, options_adapter, nifty_index):
        transport.set_response("/optionchain", {
            "data": {"last_price": 25000, "oc": {
                "25000": {
                    "ce": {"last_price": 100, "oi": 10, "volume": 1, "implied_volatility": 0.1},
                    "pe": {"last_price": 90, "oi": 8, "volume": 2, "implied_volatility": 0.12},
                }
            }},
        })
        chain = options_adapter.get_option_chain(nifty_index, "2026-07-30")
        assert transport.last_path == "/optionchain"
        assert chain["expiry"] == "2026-07-30"
        assert chain["spot"] == Decimal("25000")
        assert len(chain["strikes"]) == 1
        assert chain["strikes"][0]["strike"] == Decimal("25000")

    def test_get_option_chain_no_spot(self, transport, options_adapter, nifty_index):
        transport.set_response("/optionchain", {"data": {"oc": {}}})
        chain = options_adapter.get_option_chain(nifty_index, "2026-07-30")
        assert chain["spot"] == Decimal("0")
        assert chain["strikes"] == []


class TestExpiredOptionsData:
    def test_expiry_code_zero_maps_to_one(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": {"timestamp": [1, 2], "close": [1.0, 2.0]}, "pe": None}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "WEEK", 0, "ATM", "CALL", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["expiryCode"] == 1

    def test_expiry_code_nonzero_preserved(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": {"timestamp": [1], "close": [1.0]}, "pe": None}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "WEEK", 2, "ATM", "CALL", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["expiryCode"] == 2

    def test_expiry_flag_week(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": {"timestamp": [1], "close": [1.0]}, "pe": None}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "WEEK", 1, "ATM", "CALL", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["expiryFlag"] == "WEEK"

    def test_expiry_flag_month(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": {"timestamp": [1], "close": [1.0]}, "pe": None}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "MONTH", 1, "ATM", "CALL", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["expiryFlag"] == "MONTH"

    def test_expiry_flag_invalid_raises(self, transport, options_adapter, nifty_index):
        with pytest.raises(ValueError, match="expiry_flag must be"):
            options_adapter.get_expired_options_data(
                nifty_index, "INVALID", 1, "ATM", "CALL", "2026-07-01", "2026-07-10"
            )

    def test_option_type_call_maps_to_call(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": {"timestamp": [1], "close": [1.0]}, "pe": None}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "WEEK", 1, "ATM", "CALL", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["drvOptionType"] == "CALL"

    def test_option_type_ce_maps_to_call(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": {"timestamp": [1], "close": [1.0]}, "pe": None}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "WEEK", 1, "ATM", "CE", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["drvOptionType"] == "CALL"

    def test_option_type_put_maps_to_put(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": None, "pe": {"timestamp": [1], "close": [0.5]}}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "WEEK", 1, "ATM", "PUT", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["drvOptionType"] == "PUT"

    def test_option_type_pe_maps_to_put(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": None, "pe": {"timestamp": [1], "close": [0.5]}}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "WEEK", 1, "ATM", "PE", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["drvOptionType"] == "PUT"

    def test_option_type_invalid_raises(self, transport, options_adapter, nifty_index):
        with pytest.raises(ValueError, match="option_type must be"):
            options_adapter.get_expired_options_data(
                nifty_index, "WEEK", 1, "ATM", "INVALID", "2026-07-01", "2026-07-10"
            )

    def test_uses_nse_fno_segment(self, transport, options_adapter, nifty_index):
        transport.set_response("/charts/rollingoption", {
            "data": {"data": {"ce": {"timestamp": [1], "close": [1.0]}, "pe": None}}
        })
        options_adapter.get_expired_options_data(
            nifty_index, "WEEK", 1, "ATM", "CALL", "2026-07-01", "2026-07-10"
        )
        assert transport.last_json["exchangeSegment"] == "NSE_FNO"
        assert transport.last_json["instrument"] == "OPTIDX"


# ── Gateway options delegation ──────────────────────────────

class TestGatewayOptions:
    def test_expiry_list_delegates(self):
        t = _FakeTransport()
        t.set_response("/optionchain/expirylist", {"data": {"expiryList": ["2026-07-30"]}})
        g = _make_gateway(t)
        iid = InstrumentId.index("NSE", "NIFTY")
        assert g.expiry_list(iid) == ["2026-07-30"]

    def test_option_chain_delegates(self):
        t = _FakeTransport()
        t.set_response("/optionchain", {"data": {"last_price": 25000, "oc": {"25000": {"ce": {}, "pe": {}}}}})
        g = _make_gateway(t)
        iid = InstrumentId.index("NSE", "NIFTY")
        result = g.option_chain(iid, "2026-07-30")
        assert result["expiry"] == "2026-07-30"
        assert result["spot"] == Decimal("25000")

    def test_expired_options_data_delegates(self):
        t = _FakeTransport()
        t.set_response("/charts/rollingoption", {"data": {"data": {"ce": {}, "pe": None}}})
        g = _make_gateway(t)
        iid = InstrumentId.index("NSE", "NIFTY")
        result = g.expired_options_data(iid, "WEEK", 0, "ATM", "CALL", "2026-07-01", "2026-07-10")
        assert "ce" in result


# ── Gateway advanced orders + live-orders guard ──────────

class TestGatewayAdvancedOrders:
    def test_place_slice_order_live_gate_raises(self):
        t = _FakeTransport()
        g = _make_gateway(t)
        # place_slice_order requires a PlaceOrderCommand and live_orders=True
        from domain.commands import PlaceOrderCommand
        from domain.value_objects import CorrelationId, Quantity, Price
        with pytest.raises(RuntimeError, match="Live orders disabled"):
            g.place_slice_order(PlaceOrderCommand(
                instrument_id=InstrumentId.equity("NSE", "RELIANCE"),
                side="BUY", order_type="LIMIT",
                quantity=Quantity(value=Decimal("10")),
                price=Price(value=Decimal("2500")),
                time_in_force="DAY", correlation_id=CorrelationId(value=uuid.uuid4()),
            ))

    def test_place_super_order_live_gate_raises(self):
        t = _FakeTransport()
        g = _make_gateway(t)
        with pytest.raises(RuntimeError, match="Live orders disabled"):
            g.place_super_order({"instrument_id": InstrumentId.equity("NSE", "RELIANCE"), "transaction_type": "BUY", "quantity": 10, "price": 2500.0, "target_price": 2600.0, "stop_loss_price": 2450.0})

    def test_kill_switch_live_gate_raises(self):
        t = _FakeTransport()
        g = _make_gateway(t)
        with pytest.raises(RuntimeError, match="Live orders disabled"):
            g.kill_switch(True)

    def test_place_slice_order_allows_live(self):
        t = _FakeTransport()
        t.set_response("/orders/slicing", {})
        g = _make_gateway(t, allow_live=True)
        from domain.commands import PlaceOrderCommand
        from domain.value_objects import CorrelationId, Quantity, Price
        result = g.place_slice_order(PlaceOrderCommand(
            instrument_id=InstrumentId.equity("NSE", "RELIANCE"),
            side="BUY", order_type="LIMIT",
            quantity=Quantity(value=Decimal("10")),
            price=Price(value=Decimal("2500")),
            time_in_force="DAY", correlation_id=CorrelationId(value=uuid.uuid4()),
        ))
        assert result is not None


# ── Gateway safety + portfolio ─────────────────────────────

class TestGatewaySafety:
    def test_margin_calculator(self):
        t = _FakeTransport()
        t.set_response("/margincalculator", {"data": {"totalMargin": 25000}})
        g = _make_gateway(t)
        result = g.margin_calculator({
            "instrument_id": InstrumentId.index("NSE", "NIFTY"),
            "transaction_type": "BUY",
            "quantity": 10,
        })
        assert "totalMargin" in result.get("data", result)

    def test_fund_limits(self):
        t = _FakeTransport()
        t.set_response("/fundlimit", {"data": {"sodLimit": 5000}})
        g = _make_gateway(t)
        result = g.fund_limits()
        assert "sodLimit" in result.get("data", result)


class TestGatewayPortfolio:
    def test_ledger(self):
        t = _FakeTransport()
        t.set_response("/ledger?from-date=2026-07-01&to-date=2026-07-31", [])
        g = _make_gateway(t)
        assert g.ledger("2026-07-01", "2026-07-31") == []

    def test_trade_book(self):
        t = _FakeTransport()
        t.set_response("/trades", [])
        g = _make_gateway(t)
        assert g.trade_book() == []


class TestGatewaySafetyAndConvert:
    def test_convert_position_live_gate_raises(self):
        t = _FakeTransport()
        t.set_response("/positions/convert", {})
        g = _make_gateway(t)
        with pytest.raises(RuntimeError, match="Live orders disabled"):
            g.convert_position({"instrument_id": InstrumentId.equity("NSE", "RELIANCE"), "from_product_type": "I", "to_product_type": "D", "quantity": 10})


# ── Rate-limit hardening ───────────────────────────────────

class TestRateLimits:
    def test_quotes_bucket_is_one_rps(self):
        assert float(DHAN_RATE_LIMITS["quotes"]["sustained_rps"]) == 1.0


# ── Helpers ────────────────────────────────────────────────

def _make_gateway(transport: _FakeTransport, allow_live: bool = False) -> DhanGateway:
    from plugins.brokers.dhan.config import DhanConfig
    from plugins.brokers.dhan.connection import DhanConnection

    cfg = DhanConfig(client_id="C1", allow_live_orders=allow_live)
    conn = DhanConnection(config=cfg, transport=transport)
    conn.options = DhanOptionsAdapter(transport, conn.wire)
    conn.orders = DhanOrdersAdapter(transport, conn.wire)
    conn.portfolio = DhanPortfolioAdapter(transport, conn.wire)
    g = DhanGateway(config=cfg, transport=transport)
    g.connection = conn
    return g