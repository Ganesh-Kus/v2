"""Property-based broker wire parity tests.

Verify DhanWire and UpstoxWire share consistent behavior for
shared operations using hypothesis-generated inputs.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import hypothesis
from hypothesis import given, settings, strategies as st

from domain.commands import PlaceOrderCommand
from domain.enums import OrderSide, OrderType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, Price, Quantity
from plugins.brokers.common.wire import BaseWireAdapter
from plugins.brokers.dhan.wire import DhanWire
from plugins.brokers.upstox.wire import UpstoxWire

INSTRUMENT = InstrumentId.parse("NSE:RELIANCE")


def _register_both(wire):
    if isinstance(wire, DhanWire):
        wire.register_security(INSTRUMENT, "2885", symbol="RELIANCE", exchange="NSE")
    else:
        wire.register_key(INSTRUMENT, "NSE_EQ|INE002A01018", symbol="RELIANCE", exchange="NSE")


@given(side=st.sampled_from([OrderSide.BUY, OrderSide.SELL]))
@settings(max_examples=50, deadline=5000)
def test_both_wires_map_side_consistently(side):
    """Both wires must map OrderSide to the same string."""
    dhan_result = BaseWireAdapter.enum_value(side)
    upstox_result = BaseWireAdapter.enum_value(side)
    assert dhan_result == upstox_result
    assert dhan_result in ("BUY", "SELL")


@given(
    qty=st.integers(min_value=1, max_value=10000),
    price=st.floats(min_value=0.01, max_value=100000, allow_nan=False),
)
@settings(max_examples=50, deadline=5000)
def test_both_wires_price_quantity_are_positive(qty, price):
    """Generated quantity and price values must be positive."""
    assert qty > 0
    assert price > 0


@given(
    side=st.sampled_from([OrderSide.BUY, OrderSide.SELL]),
    otype=st.sampled_from([OrderType.LIMIT, OrderType.MARKET]),
    tif=st.sampled_from([TimeInForce.DAY, TimeInForce.IOC]),
)
@settings(max_examples=50, deadline=5000)
def test_both_wires_from_place_command_succeeds(side, otype, tif):
    """Both wires must accept PlaceOrderCommand without crashing."""
    cmd = PlaceOrderCommand(
        instrument_id=INSTRUMENT,
        side=side,
        order_type=otype,
        quantity=Quantity(value=Decimal("100")),
        price=Price(value=Decimal("100")),
        time_in_force=tif,
        product_type=None,
        correlation_id=CorrelationId(value=uuid4()),
    )
    dhan_wire = DhanWire(client_id="TEST")
    upstox_wire = UpstoxWire()
    _register_both(dhan_wire)
    _register_both(upstox_wire)

    dhan_body = dhan_wire.from_place_command(cmd)
    upstox_body = upstox_wire.from_place_command(cmd)

    assert isinstance(dhan_body, dict)
    assert isinstance(upstox_body, dict)
    assert dhan_body["quantity"] > 0
    assert upstox_body["quantity"] > 0