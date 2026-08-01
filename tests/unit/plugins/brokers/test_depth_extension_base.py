"""BaseDepthExtension — shared behavior across all broker depth extensions.

Locks REF-4's extraction: DhanDepth{20,200}Extension, UpstoxDepth20Extension,
and UpstoxDepth30Extension must all delegate identically, since they now
share one implementation instead of hand-copied ones. Upstox has no
200-level depth product (unlike Dhan) — its real second tier is 30-level L3
via a distinct mode="full_d30" feed, ported from legacy — so there is no
UpstoxDepth200Extension case here.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from domain.entities import DepthLevel, MarketDepth
from domain.value_objects import InstrumentId, Price, Quantity
from plugins.brokers.dhan.extensions import DhanDepth20Extension, DhanDepth200Extension
from plugins.brokers.upstox.extensions import UpstoxDepth20Extension, UpstoxDepth30Extension

EXTENSION_CASES = [
    (DhanDepth20Extension, "depth_20", "dhan", 20),
    (DhanDepth200Extension, "depth_200", "dhan", 200),
    (UpstoxDepth20Extension, "depth_20", "upstox", 20),
    (UpstoxDepth30Extension, "depth_30", "upstox", 30),
]


class _FakeStreaming:
    def __init__(self) -> None:
        self.calls: list[tuple[InstrumentId, Any, int]] = []

    def stream_depth(
        self, instrument_id: InstrumentId, on_depth: Any = None, *, levels: int = 20
    ) -> MarketDepth | None:
        self.calls.append((instrument_id, on_depth, levels))
        return MarketDepth(
            instrument_id=instrument_id,
            bids=(DepthLevel(price=Price(value=Decimal(1)), quantity=Quantity(value=Decimal(1))),),
            asks=(),
            timestamp=datetime.now(UTC),
        )


@pytest.mark.parametrize("cls,expected_name,expected_broker,_levels", EXTENSION_CASES)
def test_depth_extension_name_and_broker(cls, expected_name, expected_broker, _levels) -> None:
    ext = cls()
    assert ext.name == expected_name
    assert ext.broker == expected_broker
    assert repr(ext) == f"{cls.__name__}(broker='{expected_broker}')"


@pytest.mark.parametrize("cls,_name,_broker,expected_levels", EXTENSION_CASES)
def test_depth_extension_delegates_to_streaming(cls, _name, _broker, expected_levels) -> None:
    fake = _FakeStreaming()
    ext = cls(_streaming=fake)
    iid = InstrumentId.parse("NSE:RELIANCE")
    result = ext.full_depth(iid)
    assert result is not None
    assert fake.calls[0][0] == iid
    assert fake.calls[0][2] == expected_levels


@pytest.mark.parametrize("cls,_name,_broker,_levels", EXTENSION_CASES)
def test_depth_extension_no_streaming_returns_none(cls, _name, _broker, _levels) -> None:
    ext = cls(_streaming=None)
    assert ext.full_depth(InstrumentId.parse("NSE:RELIANCE")) is None


# ---------------------------------------------------------------------------
# UpstoxDepth30Extension — real full_d30 mode + NSE-only eligibility
# ---------------------------------------------------------------------------


def test_upstox_depth30_subscribes_via_full_d30_mode() -> None:
    fake = _FakeStreaming()
    ext = UpstoxDepth30Extension(_streaming=fake)
    iid = InstrumentId.parse("NSE:RELIANCE")
    ext.full_depth(iid)
    assert fake.calls[0][2] == 30


def test_upstox_depth20_subscribes_via_full_mode() -> None:
    fake = _FakeStreaming()
    ext = UpstoxDepth20Extension(_streaming=fake)
    iid = InstrumentId.parse("NSE:RELIANCE")
    ext.full_depth(iid)
    assert fake.calls[0][2] == 20


@pytest.mark.parametrize(
    "iid_str,expected",
    [
        ("NSE:RELIANCE", True),
        ("NFO:NIFTY:20260730:FUT", True),
        ("NSE:NIFTY", True),
        ("MCX:CRUDEOIL:20260819:FUT", False),
        ("BSE:RELIANCE", False),
    ],
)
def test_upstox_depth30_is_available_for_nse_segments_only(iid_str, expected) -> None:
    ext = UpstoxDepth30Extension()
    assert ext.is_available_for(InstrumentId.parse(iid_str)) is expected
