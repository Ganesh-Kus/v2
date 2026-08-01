"""Upstox v3 WS protobuf decoder — tested against REAL captured live frames.

Fixtures in tests/fixtures/upstox_ws/real_frame_{0..5}.bin were captured by
subscribing to a live MCX contract (CRUDEOIL future, mode="full") against
the real Upstox v3 feed on 2026-07-24. frame_0 is a market_info frame (no
feeds); frames 1-5 are real ticks for MCX_FO|565899.

This is stronger than synthetic fixtures — it locks the decoder against the
actual wire format Upstox sends, not our understanding of the schema.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.value_objects import InstrumentId
from plugins.brokers.upstox.wire import UpstoxWire
from plugins.brokers.upstox.ws_decoder import parse_feed_response

FIXTURE_DIR = Path(__file__).resolve().parents[3] / "fixtures" / "upstox_ws"


def _load(name: str) -> bytes:
    return (FIXTURE_DIR / name).read_bytes()


def test_market_info_frame_has_no_feeds() -> None:
    rows = parse_feed_response(_load("real_frame_0.bin"))
    assert rows == {}


@pytest.mark.parametrize("frame_num", [1, 2, 3, 4, 5])
def test_tick_frame_decodes_expected_instrument(frame_num: int) -> None:
    rows = parse_feed_response(_load(f"real_frame_{frame_num}.bin"))
    assert list(rows.keys()) == ["MCX_FO|565899"]
    row = rows["MCX_FO|565899"]
    assert row["last_price"] == 8315.0
    assert row["oi"] == 2383.0
    assert len(row["depth"]["buy"]) == 5
    assert len(row["depth"]["sell"]) == 5
    assert row["timestamp"] is not None


def test_frame_1_exact_top_of_book() -> None:
    """Cross-checked by hand against the raw protobuf fields for this frame."""
    rows = parse_feed_response(_load("real_frame_1.bin"))
    row = rows["MCX_FO|565899"]
    assert row["depth"]["buy"][0] == {"price": 8311.0, "quantity": 1}
    assert row["depth"]["sell"][0] == {"price": 8316.0, "quantity": 2}


def test_garbage_bytes_return_empty_dict() -> None:
    assert parse_feed_response(b"not a protobuf frame at all") == {}


def test_empty_bytes_return_empty_dict() -> None:
    assert parse_feed_response(b"") == {}


class TestDecoderThroughWire:
    """Full pipeline: decoded row -> UpstoxWire.to_quote/to_ltp/to_depth,
    exactly as the streaming adapter will call it (one row per instrument,
    wrapped as {"data": {key: row}})."""

    def _wire(self) -> UpstoxWire:
        wire = UpstoxWire()
        wire.register_key(InstrumentId.parse("MCX:CRUDEOIL:20260921:FUT"), "MCX_FO|565899")
        return wire

    def test_to_quote_end_to_end(self) -> None:
        wire = self._wire()
        rows = parse_feed_response(_load("real_frame_1.bin"))
        key, row = next(iter(rows.items()))
        iid = wire.reverse_instrument_key(key)
        quote = wire.to_quote({"data": {key: row}}, instrument_id=iid)
        assert quote.bid.value == 8311
        assert quote.ask.value == 8316
        assert quote.bid_size.value == 1

    def test_to_depth_end_to_end(self) -> None:
        wire = self._wire()
        rows = parse_feed_response(_load("real_frame_1.bin"))
        key, row = next(iter(rows.items()))
        iid = wire.reverse_instrument_key(key)
        depth = wire.to_depth({"data": {key: row}}, instrument_id=iid)
        assert len(depth.bids) == 5
        assert len(depth.asks) == 5
        assert depth.bids[0].price.value == 8311

    def test_to_ltp_end_to_end(self) -> None:
        wire = self._wire()
        rows = parse_feed_response(_load("real_frame_1.bin"))
        key, row = next(iter(rows.items()))
        iid = wire.reverse_instrument_key(key)
        ltp = wire.to_ltp({"data": {key: row}}, instrument_id=iid)
        assert ltp.value == 8315

    def test_reverse_instrument_key_unknown_returns_none(self) -> None:
        wire = self._wire()
        assert wire.reverse_instrument_key("NSE_FO|999999") is None
