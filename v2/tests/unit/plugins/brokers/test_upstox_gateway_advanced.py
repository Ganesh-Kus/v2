"""UpstoxGateway gap-fill methods tests (TDD phase).

Tests that UpstoxGateway exposes the methods missing vs Upstox SDK:
get_order_list, get_order_by_correlationID, get_trade_book, get_trade_history,
ledger_report, convert_position, get_fund_limits, margin_calculator, options surface.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from domain.value_objects import InstrumentId
from plugins.brokers.upstox.gateway import UpstoxGateway
from plugins.brokers.upstox.config import UpstoxConfig


def _make_gateway() -> UpstoxGateway:
    config = UpstoxConfig(allow_live_orders=True)
    gateway = UpstoxGateway(config=config)
    mock_conn = MagicMock()
    mock_conn.orders.get_order_list.return_value = [{"order_id": "ORD1"}]
    mock_conn.orders.get_order_by_correlation_id.return_value = {"order_id": "ORD1"}
    mock_conn.orders.get_trade_history.return_value = [{"trade_id": "T1"}]
    mock_conn.portfolio.get_trade_book.return_value = [{"trade_id": "T1"}]
    mock_conn.portfolio.get_ledger.return_value = [{"txn": "buy"}]
    mock_conn.portfolio.get_fund_limits.return_value = {"equity": 10000}
    mock_conn.portfolio.get_margin_requirement.return_value = {"margin": 5000}
    mock_conn.portfolio.convert_position.return_value = {"status": "converted"}
    mock_conn.options.get_expiries.return_value = ["2026-07-30", "2026-08-06"]
    mock_conn.options.get_option_chain.return_value = {"strikes": []}
    mock_conn.options.get_expired_options_data.return_value = {"ce": None, "pe": None}
    mock_conn.orders.place_slice_order.return_value = {"status": "placed"}
    mock_conn.orders.place_super_order.return_value = {"status": "placed"}
    mock_conn.orders.cancel_super_order.return_value = {"status": "cancelled"}
    mock_conn.orders.modify_super_order.return_value = {"status": "modified"}
    mock_conn.orders.place_forever.return_value = {"status": "placed"}
    mock_conn.orders.modify_forever.return_value = {"status": "modified"}
    mock_conn.orders.cancel_forever.return_value = {"status": "cancelled"}
    mock_conn.orders.get_forever.return_value = []
    mock_conn.orders.kill_switch.return_value = {"status": "activated"}
    mock_conn.orders.status_kill_switch.return_value = {"status": "active"}
    mock_conn.orders.generate_tpin.return_value = {"tpin": "123456"}
    mock_conn.orders.open_browser_for_tpin.return_value = {"url": "https:// ..."}
    mock_conn.orders.edis_inquiry.return_value = {"status": "ok"}
    mock_conn.orders.place_forever.return_value = {"status": "placed"}
    mock_conn.orders.modify_forever.return_value = {"status": "modified"}
    mock_conn.orders.cancel_forever.return_value = {"status": "cancelled"}
    mock_conn.orders.get_forever.return_value = []
    mock_conn.orders.kill_switch.return_value = {"status": "activated"}
    mock_conn.orders.status_kill_switch.return_value = {"status": "active"}
    gateway.connection = mock_conn
    return gateway


# ── Order management gaps ──────────────────────────────────────────


def test_get_order_list_delegates():
    gateway = _make_gateway()
    result = gateway.get_order_list(status="ALL")
    gateway.connection.orders.get_order_list.assert_called_once()
    assert isinstance(result, list)


def test_get_order_by_correlation_id_delegates():
    gateway = _make_gateway()
    result = gateway.get_order_by_correlation_id("cid-123")
    gateway.connection.orders.get_order_by_correlation_id.assert_called_once_with("cid-123")
    assert result is not None


def test_get_trade_history_delegates():
    iid = InstrumentId.equity("NSE", "RELIANCE")
    gateway = _make_gateway()
    result = gateway.get_trade_history(instrument_id=iid, from_date="2026-07-01", to_date="2026-07-25")
    gateway.connection.orders.get_trade_history.assert_called_once_with(
        iid, from_date="2026-07-01", to_date="2026-07-25"
    )
    assert isinstance(result, list)


# ── Portfolio gaps ─────────────────────────────────────────────────


def test_get_trade_book_delegates():
    gateway = _make_gateway()
    result = gateway.get_trade_book()
    gateway.connection.portfolio.get_trade_book.assert_called_once()
    assert isinstance(result, list)


def test_get_ledger_delegates():
    gateway = _make_gateway()
    result = gateway.get_ledger(from_date="2026-07-01", to_date="2026-07-25")
    gateway.connection.portfolio.get_ledger.assert_called_once_with(
        from_date="2026-07-01", to_date="2026-07-25"
    )
    assert isinstance(result, list)


def test_get_fund_limits_delegates():
    gateway = _make_gateway()
    result = gateway.fund_limits()
    gateway.connection.portfolio.get_fund_limits.assert_called_once()
    assert result is not None


def test_margin_calculator_delegates():
    gateway = _make_gateway()
    result = gateway.margin_calculator(body={})
    gateway.connection.portfolio.get_margin_requirement.assert_called_once_with(body={})
    assert result is not None


def test_convert_position_delegates():
    iid = InstrumentId.equity("NSE", "RELIANCE")
    gateway = _make_gateway()
    result = gateway.convert_position(instrument_id=iid, from_product="I", to_product="D", quantity=100)
    gateway.connection.portfolio.convert_position.assert_called_once_with(
        instrument_id=iid, from_product="I", to_product="D", quantity=100
    )
    assert result is not None


# ── Options surface gaps (Upstox) ──────────────────────────────────


def test_expiry_list_delegates():
    iid = InstrumentId.equity("NSE", "NIFTY")
    gateway = _make_gateway()
    result = gateway.expiry_list(instrument_id=iid)
    gateway.connection.options.get_expiries.assert_called_once_with(iid)
    assert result == ["2026-07-30", "2026-08-06"]


def test_option_chain_delegates():
    iid = InstrumentId.equity("NSE", "NIFTY")
    gateway = _make_gateway()
    result = gateway.option_chain(instrument_id=iid, expiry="2026-07-30")
    gateway.connection.options.get_option_chain.assert_called_once_with(iid, "2026-07-30")
    assert result is not None


def test_expired_options_data_delegates():
    iid = InstrumentId.equity("NSE", "NIFTY")
    gateway = _make_gateway()
    result = gateway.expired_options_data(
        instrument_id=iid, expiry_flag="WEEK", expiry_code=0,
        strike="ATM", option_type="CALL",
        from_date="2026-07-01", to_date="2026-07-25",
    )
    gateway.connection.options.get_expired_options_data.assert_called_once()
    assert result is not None


# ── Advanced order types (Upstox) ──────────────────────────────────


def test_place_slice_order_delegates():
    gateway = _make_gateway()
    result = gateway.place_slice_order(command={})
    gateway.connection.orders.place_slice_order.assert_called_once_with({})
    assert result is not None


def test_place_super_order_delegates():
    gateway = _make_gateway()
    result = gateway.place_super_order(body={})
    gateway.connection.orders.place_super_order.assert_called_once_with({})
    assert result is not None


def test_cancel_super_order_delegates():
    gateway = _make_gateway()
    result = gateway.cancel_super_order(order_id="SO123", leg_name="ENTRY")
    gateway.connection.orders.cancel_super_order.assert_called_once_with("SO123", "ENTRY")
    assert result is not None


def test_modify_super_order_delegates():
    gateway = _make_gateway()
    result = gateway.modify_super_order(order_id="SO123", body={})
    gateway.connection.orders.modify_super_order.assert_called_once_with("SO123", {})
    assert result is not None


# ── Forever orders ──────────────────────────────────────────────────


def test_place_forever_delegates():
    gateway = _make_gateway()
    result = gateway.place_forever(body={})
    gateway.connection.orders.place_forever.assert_called_once_with({})
    assert result is not None


def test_modify_forever_delegates():
    gateway = _make_gateway()
    result = gateway.modify_forever(order_id="FO123", body={})
    gateway.connection.orders.modify_forever.assert_called_once_with("FO123", {})
    assert result is not None


def test_cancel_forever_delegates():
    gateway = _make_gateway()
    result = gateway.cancel_forever(order_id="FO123")
    gateway.connection.orders.cancel_forever.assert_called_once_with("FO123")
    assert result is not None


def test_get_forever_delegates():
    gateway = _make_gateway()
    result = gateway.get_forever()
    gateway.connection.orders.get_forever.assert_called_once()
    assert isinstance(result, list)


# ── Kill switch ─────────────────────────────────────────────────────


def test_kill_switch_delegates():
    gateway = _make_gateway()
    result = gateway.kill_switch(enable=True)
    gateway.connection.orders.kill_switch.assert_called_once_with(True)
    assert result is not None


def test_status_kill_switch_delegates():
    gateway = _make_gateway()
    result = gateway.status_kill_switch()
    gateway.connection.orders.status_kill_switch.assert_called_once()
    assert result is not None


# ── eDIS ─────────────────────────────────────────────────────


def test_generate_tpin_delegates():
    iid = InstrumentId.equity("NSE", "RELIANCE")
    gateway = _make_gateway()
    result = gateway.generate_tpin(instrument_id=iid)
    gateway.connection.orders.generate_tpin.assert_called_once_with(iid, "BUY")
    assert result is not None


def test_open_browser_for_tpin_delegates():
    iid = InstrumentId.equity("NSE", "RELIANCE")
    gateway = _make_gateway()
    result = gateway.open_browser_for_tpin(instrument_id=iid)
    gateway.connection.orders.open_browser_for_tpin.assert_called_once_with(iid, "BUY")
    assert result is not None


def test_edis_inquiry_delegates():
    iid = InstrumentId.equity("NSE", "RELIANCE")
    gateway = _make_gateway()
    result = gateway.edis_inquiry(instrument_id=iid)
    gateway.connection.orders.edis_inquiry.assert_called_once_with(iid, "BUY")
    assert result is not None