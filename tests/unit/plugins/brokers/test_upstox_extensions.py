"""Upstox gateway extension tests (TDD phase).

Tests that UpstoxGateway exposes forever-order (GTT) and common extensions
via the BrokerExtensions registry.

Upstox has no super/bracket-order product (real API: supports_super_order
is false) — there is no UpstoxSuperOrderExtension, unlike Dhan.

Note: UpstoxCommonExtensions and UpstoxForeverOrderExtension are NOT
registered on UpstoxGateway by default (unlike Dhan which registers them).
Tests construct extension instances directly to verify behavior.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

from domain.commands import PlaceOrderCommand
from domain.enums import OrderSide, OrderType, ProductType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, OrderId, Price, Quantity
from plugins.brokers.upstox.extensions import (
    UpstoxCommonExtensions,
    UpstoxDepth20Extension,
    UpstoxDepth30Extension,
    UpstoxForeverOrderExtension,
)
from plugins.brokers.upstox.gateway import UpstoxGateway
from plugins.brokers.upstox.config import UpstoxConfig


def _make_gateway() -> UpstoxGateway:
    config = UpstoxConfig(allow_live_orders=True)
    gateway = UpstoxGateway(config=config)
    mock_conn = MagicMock()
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


# ── UpstoxForeverOrderExtension ─────────────


def test_forever_order_extension_is_registered():
    assert UpstoxForeverOrderExtension._broker_name == "upstox"


def test_forever_order_extension_place():
    gateway = _make_gateway()
    ext = UpstoxForeverOrderExtension(gateway)
    result = ext.place({"order_flag": "SINGLE", "transaction_type": "BUY"})
    gateway.connection.orders.place_forever.assert_called_once()
    assert result is not None


def test_forever_order_extension_cancel():
    gateway = _make_gateway()
    ext = UpstoxForeverOrderExtension(gateway)
    result = ext.cancel("FO123")
    gateway.connection.orders.cancel_forever.assert_called_once_with("FO123")
    assert result is not None


def test_forever_order_extension_modify():
    gateway = _make_gateway()
    ext = UpstoxForeverOrderExtension(gateway)
    result = ext.modify("FO123", body={})
    gateway.connection.orders.modify_forever.assert_called_once_with("FO123", {})
    assert result is not None


def test_forever_order_extension_list():
    gateway = _make_gateway()
    ext = UpstoxForeverOrderExtension(gateway)
    result = ext.list_orders()
    gateway.connection.orders.get_forever.assert_called_once()
    assert result == []


# ── UpstoxCommonExtensions ──────────────────


def test_common_extensions_is_registered():
    assert UpstoxCommonExtensions._broker_name == "upstox"


def test_common_extensions_kill_switch():
    gateway = _make_gateway()
    ext = UpstoxCommonExtensions(gateway)
    result = ext.kill_switch(enable=True)
    gateway.connection.orders.kill_switch.assert_called_once_with(True)
    assert result is not None


def test_common_extensions_fund_limits():
    gateway = _make_gateway()
    ext = UpstoxCommonExtensions(gateway)
    result = ext.fund_limits()
    gateway.connection.portfolio.get_fund_limits.assert_called_once()
    assert result is not None


def test_common_extensions_margin_calculator():
    gateway = _make_gateway()
    ext = UpstoxCommonExtensions(gateway)
    result = ext.margin_calculator(body={})
    gateway.connection.portfolio.get_margin_requirement.assert_called_once_with(body={})
    assert result is not None


# ── UpstoxDepthExtensions ───────────────────


def test_depth_20_extension_is_registered():
    assert UpstoxDepth20Extension._broker_name == "upstox"
    assert UpstoxDepth20Extension._levels == 20


def test_depth_30_extension_is_registered():
    assert UpstoxDepth30Extension._broker_name == "upstox"
    assert UpstoxDepth30Extension._levels == 30


def test_depth_extension_names_are_distinct():
    assert UpstoxDepth20Extension._level_name == "depth_20"
    assert UpstoxDepth30Extension._level_name == "depth_30"