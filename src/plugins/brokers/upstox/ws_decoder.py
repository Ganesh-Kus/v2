"""Upstox v3 WebSocket feed decoder — protobuf FeedResponse -> REST-shaped rows.

Confirmed live against the real feed (subscribed to a live MCX contract):
every binary WS message — including the very first one — is a
``FeedResponse`` protobuf with no length-prefix framing (the whole message
*is* one serialized ``FeedResponse``). This differs from legacy's decoder,
which has a dead "first message is JSON market_info text" branch that the
real v3 server no longer exercises.

Each row is shaped to match exactly what ``UpstoxWire.to_quote()``/
``to_ltp()``/``to_depth()`` already parse from REST responses (via
``_extract_row``), so the wire layer needs zero forking between WS and
REST — one row per instrument, no key-matching required since the
streaming adapter wraps exactly one row per call.

Two deliberate improvements over legacy's ``TickTranslatorAdapter`` (which
only kept top-of-book and dropped OI before building its ``Quote``): this
decoder preserves the **full** bid/ask depth ladder and open interest,
since v2's ``MarketDepth``/portfolio code needs both.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from plugins.brokers.upstox.proto import MarketDataFeed_pb2 as pb


def parse_feed_response(raw: bytes) -> dict[str, dict[str, Any]]:
    """Decode one WS binary frame into ``{instrument_key: REST-shaped row}``.

    Returns an empty dict for a ``market_info`` frame (no feeds), a
    heartbeat, or an unparseable frame — callers should skip silently
    rather than crash the connection on one bad/non-tick frame.
    """
    response = pb.FeedResponse()
    try:
        response.ParseFromString(raw)
    except Exception:  # noqa: BLE001 — unparseable frame ⇒ skip; must not crash the WS connection
        return {}

    ts_iso = _epoch_ms_to_iso(response.currentTs) if response.currentTs else None

    out: dict[str, dict[str, Any]] = {}
    for key, feed in response.feeds.items():
        which = feed.WhichOneof("FeedUnion")
        if which == "ltpc":
            out[key] = _shape_ltpc(feed.ltpc, ts_iso)
        elif which == "fullFeed":
            ff_which = feed.fullFeed.WhichOneof("FullFeedUnion")
            if ff_which == "marketFF":
                out[key] = _shape_market_full(feed.fullFeed.marketFF, ts_iso)
            elif ff_which == "indexFF":
                out[key] = _shape_index_full(feed.fullFeed.indexFF, ts_iso)
        elif which == "firstLevelWithGreeks":
            out[key] = _shape_first_level(feed.firstLevelWithGreeks, ts_iso)
    return out


def _epoch_ms_to_iso(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000, tz=UTC).isoformat()


def _shape_depth_rows(bid_ask_quotes: Any) -> dict[str, list[dict[str, Any]]]:
    """Split combined bid/ask rows (each row carries both sides) into
    separate buy/sell arrays, dropping zero-quantity sides — matches the
    quantity-filter discipline of Dhan's binary depth parser."""
    buy: list[dict[str, Any]] = []
    sell: list[dict[str, Any]] = []
    for row in bid_ask_quotes:
        if row.bidQ > 0:
            buy.append({"price": row.bidP, "quantity": row.bidQ})
        if row.askQ > 0:
            sell.append({"price": row.askP, "quantity": row.askQ})
    return {"buy": buy, "sell": sell}


def _shape_ltpc(ltpc: Any, ts_iso: str | None) -> dict[str, Any]:
    return {"last_price": ltpc.ltp, "timestamp": ts_iso, "depth": {"buy": [], "sell": []}}


def _shape_market_full(mf: Any, ts_iso: str | None) -> dict[str, Any]:
    return {
        "last_price": mf.ltpc.ltp,
        "timestamp": ts_iso,
        "depth": _shape_depth_rows(mf.marketLevel.bidAskQuote),
        "oi": mf.oi,
        "volume": mf.vtt,
        "average_price": mf.atp,
    }


def _shape_index_full(idx: Any, ts_iso: str | None) -> dict[str, Any]:
    return {"last_price": idx.ltpc.ltp, "timestamp": ts_iso, "depth": {"buy": [], "sell": []}}


def _shape_first_level(fl: Any, ts_iso: str | None) -> dict[str, Any]:
    depth = _shape_depth_rows([fl.firstDepth]) if fl.HasField("firstDepth") else {"buy": [], "sell": []}
    return {
        "last_price": fl.ltpc.ltp,
        "timestamp": ts_iso,
        "depth": depth,
        "oi": fl.oi,
        "volume": fl.vtt,
    }
