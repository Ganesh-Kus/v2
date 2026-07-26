"""Dhan gateway extension tests (TDD phase).

Tests that DhanGateway exposes super-order, forever-order, and
common extensions via the BrokerExtensions registry.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

from domain.commands import PlaceOrderCommand
from domain.enums import OrderSide, OrderType, ProductType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, OrderId, Price, Quantity
from plugins.brokers.dhan.extensions import (
    DhanCommonExtensions,
    DhanDepth20Extension,
    DhanDepth200Extension,
    DhanForeverOrderExtension,
    DhanSuperOrderExtension,
)
from plugins.brokers.dhan.gateway import DhanGateway
from plugins.brokers.dhan.config import DhanConfig


def _make_gateway() -> DhanGateway:
    config = DhanConfig(allow_live_orders=True)
    gateway = DhanGateway(config=config)
    mock_conn = MagicMock()
    mock_conn.orders.place_super_order.return_value = {"status": "placed"}
    mock_conn.orders.cancel_super_order.return_value = {"status": "cancelled"}
    mock_conn.orders.modify_super_order.return_value = {"status": "modified"}
    mock_conn.orders.place_forever.return_value = {"status": "placed"}
    mock_conn.orders.modify_forever.return_value = {"status": "modified"}
    mock_conn.orders.cancel_forever.return_value = {"status": "cancelled"}
    mock_conn.orders.get_forever.return_value = []
    mock_conn.orders.kill_switch.return_value = {"status": "activated"}
    mock_conn.orders.status_kill_switch.return_value = {"status": "active"}
    mock_conn.portfolio.get_fund_limits.return_value = {"equity": 10000}
    mock_conn.portfolio.get_margin_requirement.return_value = {"margin": 5000}
    mock_conn.options.get_expiries.return_value = ["2026-07-30", "2026-08-06"]
    mock_conn.options.get_option_chain.return_value = {"strikes": []}
    mock_conn.options.get_expired_options_data.return_value = {"ce": None, "pe": None}
    gateway.connection = mock_conn
    return gateway


def _make_command() -> PlaceOrderCommand:
    return PlaceOrderCommand(
        instrument_id=InstrumentId.equity("NSE", "RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("100")),
        price=Price(value=Decimal("2800")),
        time_in_force=TimeInForce.DAY,
        product_type=ProductType.INTRADAY,
        correlation_id=CorrelationId(value=uuid4()),
    )


# ── DhanSuperOrderExtension ──────────────────────


def test_super_order_extension_is_registered():
    gateway = _make_gateway()
    ext = gateway.extension(DhanSuperOrderExtension)
    assert isinstance(ext, DhanSuperOrderExtension)
    assert ext._broker_name == "dhan"


def test_super_order_extension_place():
    gateway = _make_gateway()
    ext = gateway.extension(DhanSuperOrderExtension)
    command = _make_command()
    result = ext.place(command)
    gateway.connection.orders.place_super_order.assert_called_once()
    assert result is not None


def test_super_order_extension_cancel():
    gateway = _make_gateway()
    ext = gateway.extension(DhanSuperOrderExtension)
    result = ext.cancel("SO123", leg_name="ENTRY")
    gateway.connection.orders.cancel_super_order.assert_called_once_with("SO123", "ENTRY")
    assert result is not None


def test_super_order_extension_modify():
    gateway = _make_gateway()
    ext = gateway.extension(DhanSuperOrderExtension)
    command = _make_command()
    result = ext.modify("SO123", command)
    gateway.connection.orders.modify_super_order.assert_called_once()
    assert result is not None


# ── DhanForeverOrderExtension ──────────────────────


def test_forever_order_extension_is_registered():
    gateway = _make_gateway()
    ext = gateway.extension(DhanForeverOrderExtension)
    assert isinstance(ext, DhanForeverOrderExtension)
    assert ext._broker_name == "dhan"


def test_forever_order_extension_place():
    gateway = _make_gateway()
    ext = gateway.extension(DhanForeverOrderExtension)
    result = ext.place({"order_flag": "SINGLE", "transaction_type": "BUY"})
    gateway.connection.orders.place_forever.assert_called_once()
    assert result is not None


def test_forever_order_extension_cancel():
    gateway = _make_gateway()
    ext = gateway.extension(DhanForeverOrderExtension)
    result = ext.cancel("FO123")
    gateway.connection.orders.cancel_forever.assert_called_once_with("FO123")
    assert result is not None


def test_forever_order_extension_modify():
    gateway = _make_gateway()
    ext = gateway.extension(DhanForeverOrderExtension)
    result = ext.modify("FO123", body={})
    gateway.connection.orders.modify_forever.assert_called_once_with("FO123", {})
    assert result is not None


def test_forever_order_extension_list():
    gateway = _make_gateway()
    ext = gateway.extension(DhanForeverOrderExtension)
    result = ext.list_orders()
    gateway.connection.orders.get_forever.assert_called_once()
    assert result == []


# ── DhanCommonExtensions ──────────────────────────


def test_common_extensions_is_registered():
    gateway = _make_gateway()
    ext = gateway.extension(DhanCommonExtensions)
    assert isinstance(ext, DhanCommonExtensions)
    assert ext._broker_name == "dhan"


def test_common_extensions_kill_switch():
    gateway = _make_gateway()
    ext = gateway.extension(DhanCommonExtensions)
    result = ext.kill_switch(enable=True)
    gateway.connection.orders.kill_switch.assert_called_once_with(True)
    assert result is not None


def test_common_extensions_fund_limits():
    gateway = _make_gateway()
    ext = gateway.extension(DhanCommonExtensions)
    result = ext.fund_limits()
    gateway.connection.portfolio.get_fund_limits.assert_called_once()
    assert result is not None


def test_common_extensions_margin_calculator():
    gateway = _make_gateway()
    ext = gateway.extension(DhanCommonExtensions)
    result = ext.margin_calculator(body={})
    gateway.connection.portfolio.get_margin_requirement.assert_called_once_with({})
    assert result is not None


# ── DhanDepthExtensions ───────────────────────────


def test_depth_20_extension_is_registered():
    gateway = _make_gateway()
    ext = gateway.extension(DhanDepth20Extension)
    assert isinstance(ext, DhanDepth20Extension)
    assert ext._broker_name == "dhan"
    assert ext._levels == 20


def test_depth_200_extension_is_registered():
    gateway = _make_gateway()
    ext = gateway.extension(DhanDepth200Extension)
    assert isinstance(ext, DhanDepth200Extension)
    assert ext._broker_name == "dhan"
    assert ext._levels == 200


def test_depth_extension_names_are_distinct():
    assert DhanDepth20Extension._level_name == "depth_20"
    assert DhanDepth200Extension._level_name == "depth_200"