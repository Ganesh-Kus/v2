"""P3: Upstox extras — news, fundamentals, IPO, mutual funds, payouts,
market intelligence. Read-only across the board except place_mf_order /
initiate_payout / modify_payout / cancel_payout (move real money) — those
must be gated at the gateway layer behind allow_live_orders.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from plugins.brokers.upstox.adapters.extras import UpstoxExtrasAdapter
from plugins.brokers.upstox.config import UpstoxConfig
from plugins.brokers.upstox.gateway import UpstoxGateway
from plugins.brokers.upstox.wire import UpstoxWire


class _FakeTransport:
    def __init__(self) -> None:
        self.last_path: str | None = None
        self.last_method: str = "GET"
        self.last_json: dict | None = None
        self.last_params: dict | None = None
        self._responses: dict[str, Any] = {}

    def set_response(self, path: str, response: Any) -> None:
        self._responses[path] = response

    def get(self, path: str, **kwargs: Any) -> Any:
        self.last_method = "GET"
        self.last_path = path
        self.last_params = kwargs.get("params")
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
def extras(transport: _FakeTransport) -> UpstoxExtrasAdapter:
    return UpstoxExtrasAdapter(transport, UpstoxWire())


# ── News ───────────────────────────────────────────────────────────────────


def test_get_news_default_category(transport, extras) -> None:
    transport.set_response("/news", {"data": {"RELIANCE": [{"headline": "H1"}]}})
    result = extras.get_news()
    assert transport.last_path == "/news"
    assert transport.last_params["category"] == "holdings"
    assert result == [{"headline": "H1"}]


def test_get_news_instrument_keys_category(transport, extras) -> None:
    transport.set_response("/news", {"data": []})
    extras.get_news(category="instrument_keys", instrument_keys=["NSE_EQ|INE002A01018"])
    assert transport.last_params["instrument_keys"] == "NSE_EQ|INE002A01018"


def test_get_news_returns_list_response(transport, extras) -> None:
    transport.set_response("/news", [{"headline": "H1"}])
    result = extras.get_news()
    assert result == [{"headline": "H1"}]


# ── Fundamentals ─────────────────────────────────────────────────────────


def test_get_financials_default_statement(transport, extras) -> None:
    transport.set_response("/fundamentals/INE002A01018/P&L", {"data": {"revenue": 1000}})
    result = extras.get_financials("INE002A01018")
    assert transport.last_path == "/fundamentals/INE002A01018/P&L"
    assert result["revenue"] == 1000


def test_get_balance_sheet(transport, extras) -> None:
    transport.set_response("/fundamentals/INE002A01018/balance_sheet", {"data": {}})
    extras.get_balance_sheet("INE002A01018")
    assert transport.last_path == "/fundamentals/INE002A01018/balance_sheet"


def test_get_cash_flow(transport, extras) -> None:
    transport.set_response("/fundamentals/INE002A01018/cash_flow", {"data": {}})
    extras.get_cash_flow("INE002A01018")
    assert transport.last_path == "/fundamentals/INE002A01018/cash_flow"


def test_get_ratios(transport, extras) -> None:
    transport.set_response("/fundamentals/INE002A01018/ratios", {"data": {}})
    extras.get_ratios("INE002A01018")
    assert transport.last_path == "/fundamentals/INE002A01018/ratios"


# ── IPO ────────────────────────────────────────────────────────────────────


def test_get_ipo_data(transport, extras) -> None:
    transport.set_response("/ipos", {"data": [{"company": "ABC"}]})
    result = extras.get_ipo_data()
    assert transport.last_path == "/ipos"
    assert transport.last_params == {"status": "open"}
    assert result == [{"company": "ABC"}]


# ── Mutual funds ────────────────────────────────────────────────────────


def test_get_mf_holdings(transport, extras) -> None:
    transport.set_response("/mutual-funds/holdings", {"data": [{"scheme": "X"}]})
    result = extras.get_mf_holdings()
    assert transport.last_path == "/mutual-funds/holdings"
    assert result == [{"scheme": "X"}]


def test_place_mf_order(transport, extras) -> None:
    transport.set_response("/mutual-funds/order", {"data": {"order_id": "MF1"}})
    result = extras.place_mf_order({"isin": "INF1", "amount": 5000})
    assert transport.last_path == "/mutual-funds/order"
    assert transport.last_method == "POST"
    assert result["order_id"] == "MF1"


# ── Payouts ─────────────────────────────────────────────────────────────


def test_get_payouts(transport, extras) -> None:
    transport.set_response("/payments/payouts", {"data": [{"payout_id": "P1"}]})
    result = extras.get_payouts()
    assert transport.last_path == "/payments/payouts"
    assert result == [{"payout_id": "P1"}]


def test_initiate_payout(transport, extras) -> None:
    transport.set_response("/payments/payouts", {"data": {"payout_id": "P1"}})
    result = extras.initiate_payout({"amount": 1000})
    assert transport.last_path == "/payments/payouts"
    assert transport.last_method == "POST"
    assert result["payout_id"] == "P1"


def test_modify_payout(transport, extras) -> None:
    transport.set_response("/payments/payouts/P1", {"data": {"payout_id": "P1"}})
    extras.modify_payout("P1", {"amount": 2000})
    assert transport.last_path == "/payments/payouts/P1"
    assert transport.last_method == "PUT"


def test_cancel_payout(transport, extras) -> None:
    transport.set_response("/payments/payouts/P1", {"data": {"status": "cancelled"}})
    extras.cancel_payout("P1")
    assert transport.last_path == "/payments/payouts/P1"
    assert transport.last_method == "DELETE"


# ── Market intelligence ───────────────────────────────────────────────────


def test_get_pcr(transport, extras) -> None:
    transport.set_response("/market/pcr", {"data": {"pcr": 1.2}})
    result = extras.get_pcr("NSE_INDEX|Nifty 50", "2026-07-30", "2026-07-26")
    assert transport.last_path == "/market/pcr"
    assert transport.last_params["instrument_key"] == "NSE_INDEX|Nifty 50"
    assert result["pcr"] == 1.2


def test_get_max_pain(transport, extras) -> None:
    transport.set_response("/market/max-pain", {"data": {"max_pain": 25000}})
    extras.get_max_pain("NSE_INDEX|Nifty 50", "2026-07-30", "2026-07-26")
    assert transport.last_path == "/market/max-pain"


def test_get_oi(transport, extras) -> None:
    transport.set_response("/market/oi", {"data": {}})
    extras.get_oi("NSE_INDEX|Nifty 50", "2026-07-30", "2026-07-26")
    assert transport.last_path == "/market/oi"


def test_get_fii_flow(transport, extras) -> None:
    transport.set_response("/market/fii", {"data": {}})
    extras.get_fii_flow()
    assert transport.last_path == "/market/fii"
    assert transport.last_params["data_type"] == "NSE_FO|INDEX_FUTURES"


def test_get_dii_flow(transport, extras) -> None:
    transport.set_response("/market/dii", {"data": {}})
    extras.get_dii_flow()
    assert transport.last_path == "/market/dii"
    assert transport.last_params["data_type"] == "NSE_EQ|CASH"


def test_get_smartlist_futures(transport, extras) -> None:
    transport.set_response("/market/smartlist/futures", {"data": {}})
    extras.get_smartlist_futures()
    assert transport.last_path == "/market/smartlist/futures"


def test_get_smartlist_options(transport, extras) -> None:
    transport.set_response("/market/smartlist/options", {"data": {}})
    extras.get_smartlist_options()
    assert transport.last_path == "/market/smartlist/options"


# ── Gateway: mutators gated, reads not ────────────────────────────────────


def _make_gateway(*, allow_live_orders: bool) -> UpstoxGateway:
    gateway = UpstoxGateway(config=UpstoxConfig(allow_live_orders=allow_live_orders))
    mock_conn = MagicMock()
    mock_conn.config.allow_live_orders = allow_live_orders
    mock_conn.extras.place_mf_order.return_value = {"order_id": "MF1"}
    mock_conn.extras.initiate_payout.return_value = {"payout_id": "P1"}
    mock_conn.extras.modify_payout.return_value = {"payout_id": "P1"}
    mock_conn.extras.cancel_payout.return_value = {"status": "cancelled"}
    mock_conn.extras.get_news.return_value = []
    mock_conn.extras.get_ipo_data.return_value = []
    mock_conn.extras.get_mf_holdings.return_value = []
    mock_conn.extras.get_payouts.return_value = []
    mock_conn.extras.get_pcr.return_value = {}
    gateway.connection = mock_conn
    return gateway


@pytest.mark.parametrize(
    "method,args",
    [
        ("place_mf_order", ({},)),
        ("initiate_payout", ({},)),
        ("modify_payout", ("P1", {})),
        ("cancel_payout", ("P1",)),
    ],
)
def test_mutators_raise_when_live_orders_disabled(method, args) -> None:
    gateway = _make_gateway(allow_live_orders=False)
    with pytest.raises(RuntimeError, match="Live orders disabled"):
        getattr(gateway, method)(*args)


def test_place_mf_order_delegates_when_enabled() -> None:
    gateway = _make_gateway(allow_live_orders=True)
    result = gateway.place_mf_order({"isin": "INF1", "amount": 5000})
    gateway.connection.extras.place_mf_order.assert_called_once()
    assert result["order_id"] == "MF1"


@pytest.mark.parametrize(
    "method,args",
    [
        ("get_news", ()),
        ("get_ipo_data", ()),
        ("get_mf_holdings", ()),
        ("get_payouts", ()),
        ("get_pcr", ("NSE_INDEX|Nifty 50", "2026-07-30", "2026-07-26")),
    ],
)
def test_reads_work_when_live_orders_disabled(method, args) -> None:
    gateway = _make_gateway(allow_live_orders=False)
    getattr(gateway, method)(*args)  # must not raise
