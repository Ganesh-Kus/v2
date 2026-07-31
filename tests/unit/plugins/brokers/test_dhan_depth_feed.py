"""Dhan dedicated depth-feed adapter regressions."""

from __future__ import annotations

import struct
import threading
from decimal import Decimal

import pytest

from domain.value_objects import InstrumentId
from plugins.brokers.dhan.adapters.depth_feed import DhanDepthFeedAdapter
from plugins.brokers.dhan.depth_parser import (
    ASK_RESPONSE_CODE,
    BID_RESPONSE_CODE,
    HEADER_SIZE,
    LEVEL_SIZE,
)
from plugins.brokers.dhan.wire import DhanWire


def _packet(response_code: int, levels: list[tuple[float, int]]) -> bytes:
    header = bytearray(HEADER_SIZE)
    header[2] = response_code
    body = bytearray()
    for price, quantity in levels:
        body.extend(struct.pack("<dII", price, quantity, 0))
    body.extend(bytearray(200 * LEVEL_SIZE - len(body)))
    return bytes(header) + body


def _adapter() -> tuple[DhanDepthFeedAdapter, InstrumentId, InstrumentId]:
    first = InstrumentId.parse("NSE:RELIANCE")
    second = InstrumentId.parse("NSE:TCS")
    wire = DhanWire()
    wire.register_security(first, "2885")
    wire.register_security(second, "11536")
    return (
        DhanDepthFeedAdapter(
            wire=wire,
            endpoint="wss://example.test",
            total_slots=200,
            header_carries_security_id=False,
            max_instruments=1,
        ),
        first,
        second,
    )


def test_depth_200_routes_implicit_security_id_to_sole_subscription() -> None:
    adapter, instrument_id, _ = _adapter()
    received = []

    adapter.stream_depth(instrument_id, on_depth=received.append, levels=200)
    adapter.feed_raw(
        _packet(BID_RESPONSE_CODE, [(1302.2, 10)])
        + _packet(ASK_RESPONSE_CODE, [(1302.3, 20)])
    )

    assert len(received) == 1
    assert received[0].instrument_id == instrument_id
    assert received[0].bids[0].price.value == Decimal("1302.2")
    assert received[0].asks[0].price.value == Decimal("1302.3")


def test_depth_200_allows_resubscription_of_same_instrument() -> None:
    adapter, first, _ = _adapter()
    adapter.stream_depth(first, levels=200)
    adapter.stream_depth(first, levels=200)


def test_unsubscribed_depth_is_not_cached_or_dispatched() -> None:
    adapter, first, _ = _adapter()
    received = []
    adapter.stream_depth(first, on_depth=received.append, levels=200)
    adapter.unstream_depth(first)

    adapter.feed_raw(_packet(BID_RESPONSE_CODE, [(1302.2, 10)]))

    assert received == []
    assert adapter._last_depth == {}


def test_depth_200_rejects_second_subscription() -> None:
    adapter, first, second = _adapter()
    adapter.stream_depth(first, levels=200)

    with pytest.raises(ValueError, match="maximum 1"):
        adapter.stream_depth(second, levels=200)


def test_unsubscribe_waits_for_inflight_callback() -> None:
    adapter, first, _ = _adapter()
    callback_started = threading.Event()
    callback_release = threading.Event()
    unsubscribe_finished = threading.Event()

    def on_depth(_depth: object) -> None:
        callback_started.set()
        assert callback_release.wait(timeout=1)

    adapter.stream_depth(first, on_depth=on_depth, levels=200)
    feed_thread = threading.Thread(
        target=lambda: adapter.feed_raw(_packet(BID_RESPONSE_CODE, [(1302.2, 10)]))
    )
    feed_thread.start()
    assert callback_started.wait(timeout=1)

    def unsubscribe() -> None:
        adapter.unstream_depth(first)
        unsubscribe_finished.set()

    unsubscribe_thread = threading.Thread(target=unsubscribe)
    unsubscribe_thread.start()
    assert not unsubscribe_finished.wait(timeout=0.1)

    callback_release.set()
    feed_thread.join(timeout=1)
    unsubscribe_thread.join(timeout=1)
    assert not feed_thread.is_alive()
    assert not unsubscribe_thread.is_alive()
    assert unsubscribe_finished.is_set()
