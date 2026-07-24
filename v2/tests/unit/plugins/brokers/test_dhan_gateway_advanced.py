"""DhanGateway gap-fill methods tests (TDD phase).

Tests that DhanGateway exposes the methods missing vs DhanHQ SDK:
modify_super_order, get_order_list, get_order_by_correlationID, get_trade_history.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from domain.value_objects import InstrumentId
from plugins.brokers.dhan.gateway import DhanGateway
from plugins.brokers.dhan.config import DhanConfig


def _make_gateway() -> DhanGateway:
    config = DhanConfig(allow_live_orders=True)
    gateway = DhanGateway(config=config)
    mock_conn = MagicMock()
    mock_conn.orders.modify_super_order.return_value = {"status": "modified"}
    mock_conn.orders.get_order_list.return_value = [{"order_id": "ORD1"}]
    mock_conn.orders.get_trade_history.return_value = [{"trade_id": "T1"}]
    mock_conn.orders.get_order_by_correlation_id.return_value = {"order_id": "ORD1"}
    gateway.connection = mock_conn
    return gateway


def test_modify_super_order_delegates():
    gateway = _make_gateway()
    result = gateway.modify_super_order("SO123", body={})
    gateway.connection.orders.modify_super_order.assert_called_once_with("SO123", {})
    assert result is not None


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