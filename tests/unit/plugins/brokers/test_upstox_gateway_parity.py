"""TDD suite for Upstox gateway feature parity — orders, portfolio, wire, gateway, rate limit."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from domain.value_objects import InstrumentId
from plugins.brokers.common.rate_limit import UPSTOX_RATE_LIMITS
from plugins.brokers.upstox.adapters.orders import UpstoxOrdersAdapter
from plugins.brokers.upstox.adapters.portfolio import UpstoxPortfolioAdapter
from plugins.brokers.upstox.gateway import UpstoxGateway
from plugins.brokers.upstox.wire import UpstoxWire


class _FakeTransport:
    def __init__(self) -> None:
        self.last_path: str | None = None
        self.last_body: dict[str, Any] | None = None
        self._responses: dict[str, Any] = {}

    def set_response(self, path: str, body: Any) -> None:
        self._responses[path] = body

    def _lookup(self, path: str) -> Any:
        # Match exact path first, then strip query string (adapters embed
        # ?instrument_token=… in the path for GET option/expiry etc.).
        if path in self._responses:
            return self._responses[path]
        base = path.split("?", 1)[0]
        return self._responses.get(base, {})

    def get(self, path: str, **kwargs: Any) -> Any:
        self.last_path = path
        return self._lookup(path)

    def post(self, path: str, **kwargs: Any) -> Any:
        self.last_path = path
        self.last_body = kwargs.get("json")
        return self._lookup(path)

    def put(self, path: str, **kwargs: Any) -> Any:
        self.last_path = path
        self.last_body = kwargs.get("json")
        return self._lookup(path)

    def delete(self, path: str, **kwargs: Any) -> Any:
        self.last_path = path
        return self._lookup(path)


@pytest.fixture
def transport() -> _FakeTransport:
    return _FakeTransport()


@pytest.fixture
def wire() -> UpstoxWire:
    return UpstoxWire()


@pytest.fixture
def orders_adapter(transport: _FakeTransport, wire: UpstoxWire) -> UpstoxOrdersAdapter:
    return UpstoxOrdersAdapter(transport, wire)


@pytest.fixture
def portfolio_adapter(transport: _FakeTransport, wire: UpstoxWire) -> UpstoxPortfolioAdapter:
    return UpstoxPortfolioAdapter(transport, wire)


@pytest.fixture
def reliance_equity(wire: UpstoxWire) -> InstrumentId:
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_key(iid, "NSE_EQ|INE002A01018", symbol="RELIANCE", exchange="NSE")
    return iid


def _make_gateway(transport: _FakeTransport) -> UpstoxGateway:
    from plugins.brokers.upstox.config import UpstoxConfig
    from plugins.brokers.upstox.connection import UpstoxConnection

    cfg = UpstoxConfig(client_id="C1", allow_live_orders=True)
    conn = UpstoxConnection(config=cfg, transport=transport)
    conn.portfolio = UpstoxPortfolioAdapter(transport, conn.wire)
    g = UpstoxGateway(config=cfg, transport=transport)
    g.connection = conn
    # Pre-register Reliance equity + NIFTY index so gateway delegation tests
    # don't hit KeyError('no wire ref registered').
    reliance = InstrumentId.equity("NSE", "RELIANCE")
    conn.wire.register_key(reliance, "NSE_EQ|INE002A01018", symbol="RELIANCE", exchange="NSE")
    nifty = InstrumentId.index("NSE", "NIFTY")
    conn.wire.register_key(nifty, "NSE_INDEX|Nifty 50", symbol="NIFTY", exchange="NSE", instrument_type="INDEX", underlying="NIFTY")
    return g


# ── Orders adapter ────────────────────────────────────────────────

_HFT = "https://api-hft.upstox.com/v3"


class TestUpstoxOrdersAdvanced:
    def test_place_slice_order(self, transport, orders_adapter, reliance_equity, wire):
        from decimal import Decimal
        from uuid import uuid4

        from domain.commands import PlaceOrderCommand
        from domain.enums import OrderSide, OrderType, TimeInForce
        from domain.value_objects import CorrelationId, Price, Quantity

        transport.set_response(f"{_HFT}/order/place", {"data": {"order_id": "slice-1"}})
        command = PlaceOrderCommand(
            instrument_id=reliance_equity,
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Quantity(value=Decimal("25")),
            price=Price(value=Decimal("2500.0")),
            time_in_force=TimeInForce.DAY,
            correlation_id=CorrelationId(value=uuid4()),
        )
        result = orders_adapter.place_slice_order(command, slice_quantity=10)
        # 25 qty / 10-per-slice -> 3 child orders (10, 10, 5)
        assert len(result) == 3
        assert transport.last_path == f"{_HFT}/order/place"

    def test_place_forever(self, transport, orders_adapter, reliance_equity):
        transport.set_response(f"{_HFT}/order/gtt/place", {"data": {"gtt_order_id": "GTT1"}})
        result = orders_adapter.place_forever({
            "instrument_id": reliance_equity,
            "transaction_type": "BUY",
            "quantity": 10,
            "trigger_price": 2480.0,
        })
        assert result is not None
        assert transport.last_path == f"{_HFT}/order/gtt/place"

    def test_modify_forever(self, transport, orders_adapter, reliance_equity):
        transport.set_response(f"{_HFT}/order/gtt/modify/FO1", {})
        result = orders_adapter.modify_forever("FO1", {
            "quantity": 10,
            "trigger_price": 2480.0,
        })
        assert result is not None
        assert transport.last_path == f"{_HFT}/order/gtt/modify/FO1"

    def test_cancel_forever(self, transport, orders_adapter):
        transport.set_response(f"{_HFT}/order/gtt/cancel/FO1", {})
        result = orders_adapter.cancel_forever("FO1")
        assert result is not None
        assert transport.last_path == f"{_HFT}/order/gtt/cancel/FO1"

    def test_get_forever_is_honest_empty_list(self, orders_adapter):
        # Upstox has no list-all GTT endpoint (matches legacy behavior).
        assert orders_adapter.get_forever() == []

    def test_get_trade_history(self, transport, orders_adapter, reliance_equity):
        transport.set_response("/order/trades/get-trades-for-day", [{"trade_id": "T1"}])
        result = orders_adapter.get_trade_history(instrument_id=reliance_equity, from_date="2026-07-01", to_date="2026-07-31")
        assert result == [{"trade_id": "T1"}]

    def test_get_order_list_with_params(self, transport, orders_adapter):
        transport.set_response("/order/retrieve-all", [{"orderId": "ORD2"}])
        params = orders_adapter.get_order_list(status="ALL", from_date="2026-07-01", to_date="2026-07-31")
        assert params == [{"orderId": "ORD2"}]

    def test_get_order_by_correlation_id_filters_client_side(self, transport, orders_adapter):
        transport.set_response(
            "/order/retrieve-all",
            [{"orderId": "ORD1", "tag": "other"}, {"orderId": "ORD2", "tag": "corr-1"}],
        )
        result = orders_adapter.get_order_by_correlation_id("corr-1")
        assert result == {"orderId": "ORD2", "tag": "corr-1"}

    def test_kill_switch_hits_user_kill_switch(self, transport, orders_adapter):
        transport.set_response("/user/kill-switch", {"status": "enabled"})
        result = orders_adapter.kill_switch(enable=True)
        assert result is not None
        assert transport.last_path == "/user/kill-switch"

    def test_status_kill_switch_hits_user_kill_switch(self, transport, orders_adapter):
        transport.set_response("/user/kill-switch", {"active": True})
        result = orders_adapter.status_kill_switch()
        assert result is not None
        assert transport.last_path == "/user/kill-switch"


# ── Portfolio adapter ─────────────────────────────────────────────

class TestUpstoxPortfolioExtras:
    def test_get_margin_requirement(self, transport, portfolio_adapter, reliance_equity):
        transport.set_response("/margin/requirement", {"margin": 5000})
        result = portfolio_adapter.get_margin_requirement({
            "instrument_id": reliance_equity,
            "transaction_type": "BUY",
            "quantity": 100,
        })
        assert "margin" in result

    def test_get_margin_requirement_requires_instrument_id(self, transport, portfolio_adapter):
        with pytest.raises(KeyError, match="instrument_id"):
            portfolio_adapter.get_margin_requirement({"transaction_type": "BUY", "quantity": 100})

    def test_get_ledger_is_honest_empty_list(self, transport, portfolio_adapter):
        # Upstox has no ledger endpoint (matches legacy behavior).
        assert portfolio_adapter.get_ledger("2026-07-01", "2026-07-31") == []

    def test_get_trade_book(self, transport, portfolio_adapter):
        transport.set_response("/order/trades/get-trades-for-day", [{"trade_id": "T1"}])
        assert portfolio_adapter.get_trade_book() == [{"trade_id": "T1"}]

    def test_get_fund_limits_uses_v3_host(self, transport, portfolio_adapter):
        transport.set_response(
            "https://api.upstox.com/v3/user/get-funds-and-margin", {"data": {"equity": {}}}
        )
        result = portfolio_adapter.get_fund_limits()
        assert result is not None
        assert transport.last_path == "https://api.upstox.com/v3/user/get-funds-and-margin"

    def test_convert_position(self, transport, portfolio_adapter, reliance_equity):
        transport.set_response("/portfolio/convert-position", {"status": "success"})
        portfolio_adapter.convert_position(instrument_id=reliance_equity, from_product="I", to_product="D", quantity=100)
        assert transport.last_path == "/portfolio/convert-position"

    def test_convert_position_requires_instrument_id(self, transport, portfolio_adapter):
        # Non-InstrumentId values fail at wire lookup (AttributeError on .exchange).
        with pytest.raises((TypeError, AttributeError, KeyError)):
            portfolio_adapter.convert_position(instrument_id="not-an-iid", from_product="I", to_product="D", quantity=100)

    def test_margin_calculator_delegates(self, transport, portfolio_adapter, reliance_equity):
        transport.set_response("/margin/requirement", {"margin": 5000, "data": {}})
        result = portfolio_adapter.get_margin_requirement({
            "instrument_id": reliance_equity,
            "transaction_type": "BUY",
            "quantity": 100,
        })
        assert result is not None


# ── Gateway delegation ────────────────────────────────────────────

class TestUpstoxGatewayOrders:
    def test_get_order_list_delegates(self):
        t = _FakeTransport()
        t.set_response("/order/retrieve-all", [])
        g = _make_gateway(t)
        assert g.get_order_list() == []

    def test_get_order_by_correlation_id_delegates(self):
        t = _FakeTransport()
        t.set_response("/order/retrieve-all", [{"orderId": "ORD1", "tag": "corr-1"}])
        g = _make_gateway(t)
        assert g.get_order_by_correlation_id("corr-1") is not None

    def test_get_trade_history_delegates(self, reliance_equity):
        t = _FakeTransport()
        t.set_response("/order/trades/get-trades-for-day", [{"trade_id": "T1"}])
        g = _make_gateway(t)
        result = g.get_trade_history(instrument_id=reliance_equity, from_date="2026-07-01", to_date="2026-07-31")
        assert result == [{"trade_id": "T1"}]

    def test_place_slice_order_delegates(self, reliance_equity):
        from decimal import Decimal
        from uuid import uuid4

        from domain.commands import PlaceOrderCommand
        from domain.enums import OrderSide, OrderType, TimeInForce
        from domain.value_objects import CorrelationId, Price, Quantity

        t = _FakeTransport()
        t.set_response(f"{_HFT}/order/place", {"data": {"order_id": "slice-1"}})
        g = _make_gateway(t)
        command = PlaceOrderCommand(
            instrument_id=reliance_equity,
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Quantity(value=Decimal("10")),
            price=Price(value=Decimal("2500.0")),
            time_in_force=TimeInForce.DAY,
            correlation_id=CorrelationId(value=uuid4()),
        )
        result = g.place_slice_order(command)
        assert result is not None

    def test_place_forever_delegates(self, reliance_equity):
        t = _FakeTransport()
        t.set_response(f"{_HFT}/order/gtt/place", {"data": {"gtt_order_id": "GTT1"}})
        g = _make_gateway(t)
        result = g.place_forever({"instrument_id": reliance_equity, "transaction_type": "BUY", "quantity": 10, "trigger_price": 2480.0})
        assert result is not None

    def test_modify_forever_delegates(self, reliance_equity):
        t = _FakeTransport()
        t.set_response(f"{_HFT}/order/gtt/modify/FO1", {})
        g = _make_gateway(t)
        result = g.modify_forever("FO1", {"quantity": 10, "trigger_price": 2480.0})
        assert result is not None

    def test_get_forever_delegates_honest_empty_list(self):
        t = _FakeTransport()
        g = _make_gateway(t)
        assert g.get_forever() == []

    def test_kill_switch_delegates(self):
        t = _FakeTransport()
        t.set_response("/user/kill-switch", {"status": "enabled"})
        g = _make_gateway(t)
        result = g.kill_switch(enable=True)
        assert result is not None

    def test_status_kill_switch_delegates(self):
        t = _FakeTransport()
        t.set_response("/user/kill-switch", {"active": True})
        g = _make_gateway(t)
        result = g.status_kill_switch()
        assert result is not None


class TestUpstoxGatewayPortfolio:
    def test_profile_delegates(self):
        t = _FakeTransport()
        t.set_response("/user/profile", {"email": "user@example.test"})
        g = _make_gateway(t)
        assert g.profile() == {"email": "user@example.test"}
        assert t.last_path == "/user/profile"

    def test_fund_limits_delegates(self):
        t = _FakeTransport()
        t.set_response(
            "https://api.upstox.com/v3/user/get-funds-and-margin", {"data": {"available": 100000}}
        )
        g = _make_gateway(t)
        result = g.fund_limits()
        assert result is not None

    def test_margin_calculator_delegates(self, reliance_equity):
        t = _FakeTransport()
        t.set_response("/margin/requirement", {"margin": 5000})
        g = _make_gateway(t)
        result = g.margin_calculator({"instrument_id": reliance_equity, "transaction_type": "BUY", "quantity": 100})
        assert result is not None

    def test_convert_position_delegates(self, reliance_equity):
        t = _FakeTransport()
        t.set_response("/portfolio/convert-position", {"status": "success"})
        g = _make_gateway(t)
        result = g.convert_position(instrument_id=reliance_equity, from_product="I", to_product="D", quantity=100)
        assert result is not None


class TestUpstoxGatewayOptions:
    def test_expiry_list_derives_from_instrument_master(self, transport):
        """The real /option/expiry REST endpoint is deprecated (HTTP 400) —
        expiry_list must derive from the loaded instrument master instead,
        same as future_chain. No REST call should be made."""
        t = _FakeTransport()
        g = _make_gateway(t)
        g.connection.instruments._rows_to_instruments(
            [
                {
                    "instrument_key": "NSE_FO|NIFTY26JUL25000CE",
                    "symbol": "NIFTY26JUL25000CE",
                    "segment": "NSE_FO",
                    "instrument_type": "CE",
                    "underlying_symbol": "NIFTY",
                    "expiry": "2026-07-30",
                    "strike_price": 25000,
                },
                {
                    "instrument_key": "NSE_FO|NIFTY26AUG25000CE",
                    "symbol": "NIFTY26AUG25000CE",
                    "segment": "NSE_FO",
                    "instrument_type": "CE",
                    "underlying_symbol": "NIFTY",
                    "expiry": "2026-08-06",
                    "strike_price": 25000,
                },
            ]
        )
        # Simulate the instrument master already being loaded (as it would be
        # via connect()'s background warm-load) so ensure_fresh() doesn't try
        # a real network download and clobber the rows seeded above.
        g.connection._instruments_loaded = True
        nifty = InstrumentId.index("NSE", "NIFTY")
        result = g.expiry_list(instrument_id=nifty)
        assert result == ["2026-07-30", "2026-08-06"]
        assert t.last_path is None or "/option/expiry" not in t.last_path

    def test_option_chain_delegates(self, transport, reliance_equity):
        t = _FakeTransport()
        t.set_response("/optionchain", {"data": {"last_price": 25000, "oc": {"25000": {"ce": {}, "pe": {}}}}})
        g = _make_gateway(t)
        result = g.option_chain(instrument_id=reliance_equity, expiry="2026-07-30")
        assert result is not None

    def test_expired_options_data_delegates(self, transport, reliance_equity):
        t = _FakeTransport()
        t.set_response("/optionchain/expired", {"data": []})
        g = _make_gateway(t)
        result = g.expired_options_data(reliance_equity, "WEEK", 0, "ATM", "CALL", "2026-07-01", "2026-07-10")
        assert result is not None


# ── Rate limits ────────────────────────────────────────────────────

class TestUpstoxRateLimits:
    def test_rate_limits_not_empty(self):
        assert UPSTOX_RATE_LIMITS is not None
        assert len(UPSTOX_RATE_LIMITS) > 0

    def test_quota_has_sustained_rps(self):
        for quota in UPSTOX_RATE_LIMITS.values():
            assert "sustained_rps" in quota
