"""Dhan binary depth-packet parser — tested against documented wire layout.

Depth-20 packets carry security_id at offset 4 (header_carries_security_id=True).
Depth-200 packets carry num_rows at offset 8 (implicit security_id per connection).
A single WS frame often batches multiple bid+ask sub-packets back-to-back —
the parser must walk every complete sub-packet, not just the first.
"""

from __future__ import annotations

import struct

import pytest

from domain.value_objects import InstrumentId
from plugins.brokers.dhan.depth_parser import (
    HEADER_SIZE,
    LEVEL_SIZE,
    ASK_RESPONSE_CODE,
    BID_RESPONSE_CODE,
    depth_frame_to_market_depth,
    parse_depth_frame,
    shape_depth_dict,
)
from plugins.brokers.dhan.wire import DhanWire


# ── Helpers ──────────────────────────────────────────────────────────


def _build_packet(
    response_code: int,
    levels: list[tuple[float, int]],
    header_value: int = 0,
    header_carries_security_id: bool = True,
    total_slots: int = 20,
) -> bytes:
    """Build one binary depth sub-packet padded to the full packet size.

    Dhan pads each sub-packet to ``HEADER_SIZE + total_slots * LEVEL_SIZE``
    even when fewer levels are active — the parser walks every full slot.
    """
    header = bytearray(HEADER_SIZE)
    header[2] = response_code
    if header_carries_security_id:
        struct.pack_into("<I", header, 4, header_value)
    else:
        struct.pack_into("<I", header, 8, header_value)

    body = bytearray()
    for price, qty in levels:
        body += struct.pack("<d", price)
        body += struct.pack("<I", qty)
        body += struct.pack("<I", 0)  # orders

    # Pad remaining slots to full packet size
    expected_body = total_slots * LEVEL_SIZE
    if len(body) < expected_body:
        body += bytearray(expected_body - len(body))

    return bytes(header) + body


def _wire() -> DhanWire:
    w = DhanWire()
    w.register_security(
        InstrumentId.parse("NSE:RELIANCE"),
        "2885",
    )
    w.register_security(
        InstrumentId.parse("MCX:CRUDEOIL:20260921:FUT"),
        "565899",
    )
    return w


# ── Tests ────────────────────────────────────────────────────────────


class TestParseDepthFrame:
    def test_bid_packet_decodes(self) -> None:
        pkt = _build_packet(BID_RESPONSE_CODE, [(8311.0, 1), (8310.0, 2)])
        frames = parse_depth_frame(pkt, total_slots=20)
        assert len(frames) == 1
        assert frames[0]["side"] == "bids"
        assert len(frames[0]["levels"]) == 2

    def test_ask_packet_decodes(self) -> None:
        pkt = _build_packet(ASK_RESPONSE_CODE, [(8316.0, 2), (8317.0, 1)])
        frames = parse_depth_frame(pkt, total_slots=20)
        assert len(frames) == 1
        assert frames[0]["side"] == "asks"
        assert len(frames[0]["levels"]) == 2

    def test_zero_qty_levels_dropped(self) -> None:
        pkt = _build_packet(
            BID_RESPONSE_CODE,
            [(8311.0, 1), (8310.0, 0)],
        )
        frames = parse_depth_frame(pkt, total_slots=20)
        levels = frames[0]["levels"]
        assert len(levels) == 1
        assert levels[0].quantity.value == 1

    def test_multi_packet_per_frame_walk_bid_then_ask(self) -> None:
        """Regression: Dhan batches BID then ASK sub-packets in one frame."""
        bid = _build_packet(BID_RESPONSE_CODE, [(8311.0, 1)], header_value=2885)
        ask = _build_packet(ASK_RESPONSE_CODE, [(8316.0, 2)], header_value=2885)
        frames = parse_depth_frame(bid + ask, total_slots=20)
        assert len(frames) == 2
        assert frames[0]["side"] == "bids"
        assert frames[1]["side"] == "asks"

    def test_garbage_short_returns_empty(self) -> None:
        assert parse_depth_frame(b"xyz", total_slots=20) == []

    def test_partial_packet_at_tail_skipped(self) -> None:
        """A trailing partial sub-packet (less than HEADER_SIZE) is skipped."""
        good = _build_packet(BID_RESPONSE_CODE, [(8311.0, 1)], header_value=2885)
        frames = parse_depth_frame(good + b"\x00\x00", total_slots=20)
        assert len(frames) == 1

    def test_depth20_header_carries_security_id(self) -> None:
        pkt = _build_packet(BID_RESPONSE_CODE, [(8311.0, 1)], header_value=2885)
        frames = parse_depth_frame(pkt, total_slots=20)
        assert frames[0]["security_id"] == 2885

    def test_depth200_header_carries_num_rows(self) -> None:
        pkt = _build_packet(
            BID_RESPONSE_CODE,
            [(8311.0, 1)],
            header_value=1,
            header_carries_security_id=False,
        )
        frames = parse_depth_frame(pkt, total_slots=200)
        assert frames[0]["security_id"] == 0  # implicit — caller passes 0


class TestShapeDepthDict:
    def test_buy_and_sell_separate(self) -> None:
        packets = [
            {"side": "bids", "levels": [("mock", "level")], "security_id": 2885},
            {"side": "asks", "levels": [("mock", "level")], "security_id": 2885},
        ]
        # shape_depth_dict operates on parse_depth_frame output so we
        # need real DepthLevel objects — test via parse_depth_frame round-trip.
        bid = _build_packet(BID_RESPONSE_CODE, [(8311.0, 1), (8310.0, 5)], header_value=2885)
        ask = _build_packet(ASK_RESPONSE_CODE, [(8316.0, 2), (8317.0, 3)], header_value=2885)
        pkts = parse_depth_frame(bid + ask, total_slots=20)
        result = shape_depth_dict(pkts)
        assert len(result["buy"]) == 2
        assert len(result["sell"]) == 2
        assert result["buy"][0]["price"] == 8311.0
        assert result["buy"][0]["quantity"] == 1


class TestDepthFrameToMarketDepth:
    def test_round_trip_bid_ask(self) -> None:
        bid = _build_packet(
            BID_RESPONSE_CODE,
            [(8311.0, 1), (8310.0, 5)],
            header_value=2885,
        )
        ask = _build_packet(
            ASK_RESPONSE_CODE,
            [(8316.0, 2), (8317.0, 3)],
            header_value=2885,
        )
        depth = depth_frame_to_market_depth(
            bid + ask,
            InstrumentId.parse("NSE:RELIANCE"),
            total_slots=20,
            header_carries_security_id=True,
            security_id=2885,
        )
        assert depth is not None
        assert len(depth.bids) == 2
        assert len(depth.asks) == 2
        assert depth.bids[0].price.value == 8311.0
        assert depth.bids[0].quantity.value == 1
        assert depth.asks[0].price.value == 8316.0
        assert depth.asks[0].quantity.value == 2

    def test_empty_bytes_returns_none(self) -> None:
        assert depth_frame_to_market_depth(b"", InstrumentId.parse("NSE:RELIANCE")) is None

    def test_garbage_bytes_returns_none(self) -> None:
        assert (
            depth_frame_to_market_depth(
                b"not a binary depth frame",
                InstrumentId.parse("NSE:RELIANCE"),
            )
            is None
        )
