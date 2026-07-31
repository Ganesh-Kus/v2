"""Dhan binary depth-packet parser (depth-20 and depth-200 wire format).

Each binary packet carries a 12-byte header followed by N level entries.
Dhan batches multiple bid+ask sub-packets back-to-back in a single WS
frame, so the parser walks every complete sub-packet rather than only
the first — otherwise the ask side is silently dropped.

This is a thin, stateless port of the legacy
``brokers.providers.dhan.market_data.depth_parser.DepthPacketParser``
adapted to v2's domain types and dict-shaping conventions.
"""

from __future__ import annotations

import struct
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from domain.entities import DepthLevel, MarketDepth
from domain.value_objects import InstrumentId, Price, Quantity

# Header / level layout — must match production Dhan binary protocol.
HEADER_SIZE = 12
LEVEL_SIZE = 16  # 8 bytes price + 4 bytes quantity + 4 bytes orders
BID_RESPONSE_CODE = 41
ASK_RESPONSE_CODE = 51


def parse_depth_frame(
    raw: bytes,
    *,
    total_slots: int = 20,
    header_carries_security_id: bool = True,
    security_id: int | None = None,
) -> list[dict[str, Any]]:
    """Parse one or more depth sub-packets from a binary WS frame.

    Returns a list of dicts shaped for ``DhanWire.to_depth()`` consumption:
    ``{"buy": [...], "sell": [...]}`` with price/quantity entries.

    Multi-packet-per-frame handling: walks every complete ``HEADER_SIZE +
    total_slots * LEVEL_SIZE`` chunk in the buffer, skipping incomplete
    tails silently.
    """
    packet_size = HEADER_SIZE + total_slots * LEVEL_SIZE
    result: list[dict[str, Any]] = []

    if len(raw) < HEADER_SIZE:
        return result

    offset = 0
    while offset + HEADER_SIZE <= len(raw):
        chunk = raw[offset : offset + packet_size]
        if len(chunk) < HEADER_SIZE:
            break

        response_code = chunk[2]
        if response_code not in (BID_RESPONSE_CODE, ASK_RESPONSE_CODE):
            offset += packet_size
            continue

        side = "bids" if response_code == BID_RESPONSE_CODE else "asks"
        levels = _parse_levels(chunk, total_slots)

        if header_carries_security_id:
            sec_id = struct.unpack_from("<I", chunk, 4)[0]
        else:
            # Depth-200: security_id is implicit per connection.
            sec_id = security_id or 0

        result.append(
            {"side": side, "levels": levels, "security_id": sec_id}
        )
        offset += packet_size

    return result


def _parse_levels(data: bytes, total_slots: int) -> list[DepthLevel]:
    levels: list[DepthLevel] = []
    for i in range(total_slots):
        offset = HEADER_SIZE + (i * LEVEL_SIZE)
        if offset + LEVEL_SIZE > len(data):
            break
        price = struct.unpack_from("<d", data, offset)[0]
        quantity = struct.unpack_from("<I", data, offset + 8)[0]
        if quantity > 0:
            levels.append(
                DepthLevel(
                    price=Price(value=Decimal(str(round(price, 2)))),
                    quantity=Quantity(value=Decimal(str(quantity))),
                )
            )
    return levels


def shape_depth_dict(
    packets: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Merge parsed packets into ``{"buy": [...], "sell": [...]}`` shape.

    Each side keeps only rows with quantity > 0 (matches the quantity-
    filter discipline used throughout v2's depth handling).
    """
    buy: list[dict[str, Any]] = []
    sell: list[dict[str, Any]] = []
    for pkt in packets:
        for level in pkt["levels"]:
            row = {"price": level.price.value, "quantity": level.quantity.value}
            if pkt["side"] == "bids":
                buy.append(row)
            else:
                sell.append(row)
    return {"buy": buy, "sell": sell}


def depth_frame_to_market_depth(
    raw: bytes,
    instrument_id: InstrumentId,
    *,
    total_slots: int = 20,
    header_carries_security_id: bool = True,
    security_id: int | None = None,
) -> MarketDepth | None:
    """Parse a binary depth frame and return a ``MarketDepth`` domain object.

    Returns ``None`` for empty/parseable frames so callers can skip
    silently rather than crash the connection on one bad packet.
    """
    packets = parse_depth_frame(
        raw,
        total_slots=total_slots,
        header_carries_security_id=header_carries_security_id,
        security_id=security_id,
    )
    if not packets:
        return None

    depth = shape_depth_dict(packets)
    return MarketDepth(
        instrument_id=instrument_id,
        bids=tuple(
            DepthLevel(
                price=Price(value=Decimal(str(b["price"]))),
                quantity=Quantity(value=Decimal(str(b["quantity"]))),
            )
            for b in depth["buy"]
        ),
        asks=tuple(
            DepthLevel(
                price=Price(value=Decimal(str(a["price"]))),
                quantity=Quantity(value=Decimal(str(a["quantity"]))),
            )
            for a in depth["sell"]
        ),
        timestamp=datetime.now(timezone.utc),
    )
