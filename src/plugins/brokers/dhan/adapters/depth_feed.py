"""Dhan dedicated depth-feed WebSocket adapters (depth-20 and depth-20).

Dhan's real 20-level and 200-level depth data arrives via two
separate dedicated binary-WebSocket feeds — not embedded in the
regular quote feed (``RequestCode: 15``).  This module creates
the two connection types so ``DhanDepth20Extension`` and
``DhanDepth200Extension`` route through the correct wire instead
of reusing the quote stream.

Depth-20 shares one connection across up to 50 instruments.
Depth-200 uses one connection per instrument (Dhan API limitation).
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from domain.entities import DepthLevel, MarketDepth
from domain.value_objects import InstrumentId, Price, Quantity
from plugins.brokers.common.ws_reconnect import ReconnectConfig, WsReconnectManager
from plugins.brokers.dhan.depth_parser import (
    HEADER_SIZE,
    parse_depth_frame,
    shape_depth_dict,
)
from shared.errors import MappingError

logger = logging.getLogger(__name__)

OnDepth = Callable[[MarketDepth], None]
WsFactory = Callable[[str], Any]


def _subscribe_payload(instrument_id: InstrumentId, wire: Any) -> str:
    """Build the JSON subscribe message for a depth WS feed."""
    sec = wire.security_id(instrument_id)
    segment = wire.get_segment(instrument_id)
    return json.dumps(
        {
            "RequestCode": 23,
            "InstrumentCount": 1,
            "InstrumentList": [{"ExchangeSegment": segment, "SecurityId": sec}],
        }
    )


class DhanDepthFeedAdapter:
    """Thin adapter wrapping a dedicated Dhan depth WebSocket connection.

    Handles connect/reconnect via ``WsReconnectManager``, binary-frame
    parsing via ``parse_depth_frame()``, and callback dispatch.

    ``stream_depth()`` is the interface method consumed by
    ``BaseDepthExtension.full_depth()`` — it matches the
    ``stream_depth(instrument_id, on_depth=...)`` shape that
    ``DhanStreamingAdapter`` already implements.
    """

    def __init__(
        self,
        *,
        wire: Any,
        endpoint: str,
        total_slots: int = 20,
        header_carries_security_id: bool = True,
        max_instruments: int = 50,
        token_provider: Callable[[], str] | None = None,
        client_id: str = "",
        ws_factory: WsFactory | None = None,
        reconnect_config: ReconnectConfig | None = None,
    ) -> None:
        self._wire = wire
        self._endpoint = endpoint
        self._total_slots = total_slots
        self._header_carries_security_id = header_carries_security_id
        self._max_instruments = max_instruments
        self._token_provider = token_provider or (lambda: "")
        self._client_id = client_id
        self._ws_factory = ws_factory
        self._depth_subs: dict[str, OnDepth | None] = {}
        self._subscription_generation: dict[str, int] = {}
        self._dispatch_locks: dict[str, threading.RLock] = {}
        self._last_depth: dict[str, MarketDepth] = {}
        self._ws: Any | None = None
        self._reconnect_manager = WsReconnectManager(reconnect_config)
        self._lock = threading.RLock()

    # ── Public interface (matches BaseDepthExtension._streaming contract) ──

    def stream_depth(
        self,
        instrument_id: InstrumentId,
        on_depth: OnDepth | None = None,
        *,
        levels: int = 20,
    ) -> MarketDepth | None:
        """Subscribe to depth for *instrument_id* on this dedicated feed.

        ``levels`` is accepted for interface parity with
        ``BaseDepthExtension.full_depth()`` but this adapter already
        knows its own level count — the value is validated silently.
        Returns the most recently cached depth (or ``None`` until the
        first binary packet arrives).
        """
        with self._lock:
            if (
                instrument_id.value not in self._depth_subs
                and len(self._depth_subs) >= self._max_instruments
            ):
                raise ValueError(
                    f"depth feed supports a maximum {self._max_instruments} instrument(s)"
                )
            key = instrument_id.value
            self._depth_subs[key] = on_depth
            self._subscription_generation[key] = self._subscription_generation.get(key, 0) + 1
        self._ensure_ws()
        if self._ws is not None and hasattr(self._ws, "send"):
            self._ws.send(_subscribe_payload(instrument_id, self._wire))
        return self._last_depth.get(instrument_id.value)

    def unstream_depth(self, instrument_id: InstrumentId) -> None:
        key = instrument_id.value
        with self._lock:
            self._depth_subs.pop(key, None)
            self._last_depth.pop(key, None)
            self._subscription_generation[key] = self._subscription_generation.get(key, 0) + 1
            dispatch_lock = self._dispatch_locks.get(key)
        if dispatch_lock is not None:
            # Wait for an already-running callback, but do not hold the state
            # lock while waiting or while user code executes.
            with dispatch_lock:
                pass

    def feed_raw(self, raw: bytes) -> None:
        """Decode one raw binary depth WS frame and dispatch callbacks.

        Unresolvable or empty frames are skipped silently.
        """
        if not raw or len(raw) < HEADER_SIZE:
            return

        # security_id is implicit for depth-200 per-connection — pass 0
        # so parse_depth_frame knows not to look for it in the header.
        sec_id = 0 if not self._header_carries_security_id else None

        packets = parse_depth_frame(
            raw,
            total_slots=self._total_slots,
            header_carries_security_id=self._header_carries_security_id,
            security_id=sec_id,
        )
        if not packets:
            return

        # Group packets by instrument key.  For depth-20 the key comes
        # from the header; for depth-200 it is implicit (first subscribed
        # instrument on this connection).
        by_key: dict[str, list[dict[str, Any]]] = {}
        for pkt in packets:
            key = str(pkt["security_id"])
            by_key.setdefault(key, []).append(pkt)

        for key_str, pkts in by_key.items():
            iid = self._resolve_instrument(key_str)
            if iid is None:
                continue
            depth_dict = shape_depth_dict(pkts)
            if not depth_dict["buy"] and not depth_dict["sell"]:
                continue
            with self._lock:
                # A receive thread can finish decoding while another thread
                # unsubscribes. Do not resurrect a removed cache entry.
                key = iid.value
                if key not in self._depth_subs:
                    continue
                generation = self._subscription_generation.get(key, 0)
                dispatch_lock = self._dispatch_locks.setdefault(
                    key, threading.RLock()
                )
                depth = MarketDepth(
                    instrument_id=iid,
                    bids=tuple(
                        DepthLevel(
                            price=Price(value=Decimal(str(b["price"]))),
                            quantity=Quantity(value=Decimal(str(b["quantity"]))),
                        )
                        for b in depth_dict["buy"]
                    ),
                    asks=tuple(
                        DepthLevel(
                            price=Price(value=Decimal(str(a["price"]))),
                            quantity=Quantity(value=Decimal(str(a["quantity"]))),
                        )
                        for a in depth_dict["sell"]
                    ),
                    timestamp=datetime.now(UTC),
                )
                self._last_depth[key] = depth
                cb = self._depth_subs.get(key)
            if cb is not None:
                # Serialize callback delivery with unsubscription. The state
                # lock is intentionally not held while invoking user code.
                with dispatch_lock:
                    with self._lock:
                        current = self._depth_subs.get(key)
                        if (
                            current is not cb
                            or self._subscription_generation.get(key) != generation
                        ):
                            continue
                    cb(depth)

    def close(self) -> None:
        if self._ws is not None and hasattr(self._ws, "close"):
            self._ws.close()
        self._ws = None

    # ── Internal helpers ─────────────────────────────────────────────────

    def _resolve_instrument(self, key_str: str) -> InstrumentId | None:
        """Resolve a packet ID, or the sole subscription for depth-200."""
        if not self._header_carries_security_id and key_str == "0":
            with self._lock:
                subscriptions = tuple(self._depth_subs)
            if len(subscriptions) == 1:
                return InstrumentId.parse(subscriptions[0])
        return self._wire.reverse_security_id(key_str)

    def _ensure_ws(self) -> None:
        if self._ws is not None or self._ws_factory is None:
            return
        url = self._endpoint
        token = self._token_provider()
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}token={token}&clientId={self._client_id}&authType=2"
        self._ws = self._ws_factory(url)
        self._reconnect_manager.on_connect()
        threading.Thread(target=self._receive_loop, daemon=True).start()

    def _receive_loop(self) -> None:
        ws = self._ws
        while ws is not None and ws is self._ws:
            try:
                raw = ws.recv()
            except Exception as exc:
                logger.warning("dhan_depth_ws_recv_failed", exc_info=True, extra={"error": str(exc)})
                self._handle_ws_close()
                return
            if isinstance(raw, (bytes, bytearray)):
                try:
                    self.feed_raw(bytes(raw))
                except Exception:
                    logger.warning("dhan_depth_feed_raw_dispatch_failed", exc_info=True)
            # Non-bytes (text) frames are ignored — dedicated depth
            # feeds only emit binary packets.

    def _handle_ws_close(self, close_code: int = 0, close_msg: str = "") -> None:
        self._reconnect_manager.on_close()
        self._ws = None
        thread = threading.Thread(target=self._do_reconnect, daemon=True)
        thread.start()

    def _do_reconnect(self) -> None:
        self._reconnect_manager.on_disconnect(
            reconnect_fn=self._ensure_ws,
            replay_fn=self._replay_subscriptions,
        )

    def _replay_subscriptions(self) -> None:
        with self._lock:
            subs = list(self._depth_subs.keys())
        for iid_str in subs:
            try:
                iid = InstrumentId.parse(iid_str)
                self._send_subscribe(iid)
            except (ValueError, MappingError):
                continue

    def _send_subscribe(self, instrument_id: InstrumentId) -> None:
        if self._ws is not None and hasattr(self._ws, "send"):
            self._ws.send(_subscribe_payload(instrument_id, self._wire))
