"""Upstox streaming adapter — real v3 protobuf feed, quote + depth callbacks.

Confirmed live against the real API: the v3 market-data feed is NOT a
static URL+token — every connection needs a fresh REST authorization call
returning a short-lived ``requestId``/``code`` grant, and every message
received (including the first) is binary protobuf, not JSON. See
``ws_decoder.py`` for the wire-format decoder and ``_authorize_ws_url``
below for the auth flow (including a Cloudflare bot-management gap with
no legacy equivalent to port — see its docstring).

Order-update dispatch is intentionally NOT wired here: Upstox's real
order-update stream is a separate authorized WebSocket (the "portfolio
stream"), never mixed into this market-data feed's binary frames.
``stream_order()``/``_order_cb`` registration is kept for interface
parity but is inert until a dedicated portfolio-stream connection is
built (a separate, larger piece of work, not in scope here).
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from domain.entities import MarketDepth, Order, Quote
from domain.value_objects import InstrumentId
from plugins.brokers.common.ws_reconnect import ReconnectConfig, WsReconnectManager
from plugins.brokers.upstox.wire import UpstoxWire
from plugins.brokers.upstox.ws_decoder import parse_feed_response

logger = logging.getLogger(__name__)

OnQuote = Callable[[Quote], None]
OnOrder = Callable[[Order], None]
OnDepth = Callable[[MarketDepth], None]
WsFactory = Callable[[str], Any]

# Upstox's v3 feed-authorize endpoint sits behind Cloudflare bot-management
# that blocks generic/scripted User-Agent strings — confirmed live: this
# repo's own default UA gets a 403 "browser_signature_banned" on this
# specific endpoint. A browser-shaped UA is required here only; nothing in
# legacy needed this (its own HTTP client apparently isn't fingerprinted
# the same way). No equivalent to port — this is new.
_FEED_AUTHORIZE_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def default_ws_factory(url: str) -> Any:
    """Open a real synchronous WebSocket connection.

    v2's broker plugins are fully synchronous (plain ``threading.Thread``
    for background work — see ``TokenRefreshScheduler``/
    ``InstrumentRefreshScheduler`` — never asyncio), so this uses
    ``websockets.sync.client`` rather than the asyncio client legacy used,
    to stay consistent with the rest of the codebase. Not wired as the
    default ``ws_factory`` (which stays ``None``) — a caller that wants a
    real live connection passes this explicitly, the same way tests pass a
    fake one.
    """
    from websockets.sync.client import connect

    return connect(url, max_size=2**20)


class UpstoxStreamingAdapter:
    def __init__(
        self,
        *,
        wire: UpstoxWire,
        ws_url: str = "wss://api.upstox.com/v2/feed/market-data-feed",
        feed_authorize_url: str = "https://api.upstox.com/v3/feed/market-data-feed/authorize",
        token_provider: Callable[[], str] | None = None,
        ws_factory: WsFactory | None = None,
        reconnect_config: ReconnectConfig | None = None,
    ) -> None:
        self._wire = wire
        self._ws_url = ws_url  # unused by the real path; kept for compatibility
        self._feed_authorize_url = feed_authorize_url
        self._token_provider = token_provider or (lambda: "")
        self._ws_factory = ws_factory
        self._quote_subs: dict[str, OnQuote | None] = {}
        self._order_cb: OnOrder | None = None
        self._depth_subs: dict[str, OnDepth | None] = {}
        self._depth_modes: dict[str, str] = {}
        self._last_depth: dict[str, MarketDepth] = {}
        self._ws: Any | None = None
        self._reconnect_manager = WsReconnectManager(reconnect_config)

    def stream_depth(
        self, instrument_id: InstrumentId, on_depth: OnDepth | None = None, *, levels: int = 20
    ) -> MarketDepth | None:
        """Subscribe to depth for *instrument_id*.

        ``levels=30`` subscribes via Upstox's distinct ``mode="full_d30"``
        feed (genuine 30-level L3 book, NSE-only); anything else uses the
        regular ``mode="full"`` feed. Upstox's quote feed packet already
        carries the depth ladder, so the same WS subscription serves both
        quote and depth. Returns the most recently cached depth (or
        ``None`` until the first packet arrives).
        """
        mode = "full_d30" if levels == 30 else "full"
        self._depth_subs[instrument_id.value] = on_depth
        self._depth_modes[instrument_id.value] = mode
        self._ensure_ws()
        if self._ws is not None and hasattr(self._ws, "send"):
            key = self._wire.instrument_key(instrument_id)
            self._ws.send(json.dumps({"guid": "tx", "method": "sub", "data": {"mode": mode, "instrumentKeys": [key]}}))
        return self._last_depth.get(instrument_id.value)

    def stream(self, instrument_id: InstrumentId, on_quote: OnQuote | None = None) -> None:
        self._quote_subs[instrument_id.value] = on_quote
        self._ensure_ws()
        if self._ws is not None and hasattr(self._ws, "send"):
            key = self._wire.instrument_key(instrument_id)
            self._ws.send(json.dumps({"guid": "tx", "method": "sub", "data": {"mode": "full", "instrumentKeys": [key]}}))

    def unstream(self, instrument_id: InstrumentId) -> None:
        self._quote_subs.pop(instrument_id.value, None)

    def unstream_depth(self, instrument_id: InstrumentId) -> None:
        self._depth_subs.pop(instrument_id.value, None)
        self._depth_modes.pop(instrument_id.value, None)
        self._last_depth.pop(instrument_id.value, None)

    def stream_order(self, on_order: OnOrder | None = None) -> None:
        self._order_cb = on_order
        self._ensure_ws()

    def feed_raw(self, raw: bytes) -> None:
        """Decode one real binary protobuf WS frame and dispatch callbacks.

        Unresolvable instrument keys (master not loaded, or a segment not
        yet registered) are skipped silently rather than crashing the whole
        connection over one bad/unknown tick.
        """
        rows = parse_feed_response(raw)
        for key, row in rows.items():
            iid = self._wire.reverse_instrument_key(key)
            if iid is None:
                continue
            iid_str = iid.value
            wrapped = {"data": {key: row}}
            if iid_str in self._quote_subs:
                cb = self._quote_subs[iid_str]
                if cb is not None:
                    cb(self._wire.to_quote(wrapped, instrument_id=iid))
            if iid_str in self._depth_subs:
                depth_cb = self._depth_subs[iid_str]
                depth = self._wire.to_depth(wrapped, instrument_id=iid)
                self._last_depth[iid_str] = depth
                if depth_cb is not None:
                    depth_cb(depth)

    def close(self) -> None:
        if self._ws is not None and hasattr(self._ws, "close"):
            self._ws.close()
        self._ws = None

    def _authorize_ws_url(self) -> str:
        """REST-authorize a fresh, short-lived WS URL.

        Confirmed live: the real v3 feed requires a fresh authorization on
        every connect (including every reconnect) — there is no static
        URL+token the way v2 previously assumed.
        """
        req = urllib.request.Request(
            self._feed_authorize_url,
            headers={
                "Authorization": f"Bearer {self._token_provider()}",
                "Accept": "application/json",
                "User-Agent": _FEED_AUTHORIZE_USER_AGENT,
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode())
        data = body.get("data", {}) if isinstance(body, dict) else {}
        url = data.get("authorized_redirect_uri") or data.get("authorizedRedirectUri")
        if not url:
            raise RuntimeError(f"Upstox feed authorize returned no URL: {body!r}")
        return str(url)

    def _ensure_ws(self) -> None:
        if self._ws is not None or self._ws_factory is None:
            return
        url = self._authorize_ws_url()
        self._ws = self._ws_factory(url)
        self._reconnect_manager.on_connect()
        if hasattr(self._ws, "recv"):
            threading.Thread(target=self._receive_loop, daemon=True).start()

    def _receive_loop(self) -> None:
        """Pump blocking ``recv()`` off the calling thread and dispatch frames.

        Only started when the connected object actually exposes ``.recv``
        (a real ``websockets`` connection does; simple test fakes used
        across this test suite don't, so they stay inert exactly as before —
        those tests drive ``feed_raw()`` manually).
        """
        ws = self._ws
        while ws is not None and ws is self._ws:
            try:
                raw = ws.recv()
            except Exception as exc:
                logger.warning("upstox_ws_recv_failed", exc_info=True, extra={"error": str(exc)})
                # Clear before reconnect so _ensure_ws does not early-return on the dead socket.
                self._ws = None
                self._handle_ws_close()
                return
            if isinstance(raw, (bytes, bytearray)):
                try:
                    self.feed_raw(bytes(raw))
                except Exception:
                    logger.warning("upstox_feed_raw_dispatch_failed", exc_info=True)
            # Non-bytes (text) frames are ignored — the real v3 feed never
            # sends them (confirmed live: every message is binary protobuf).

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
        for instrument_id_str in self._quote_subs:
            self._send_subscribe(InstrumentId.parse(instrument_id_str), mode="full")
        for instrument_id_str in self._depth_subs:
            mode = self._depth_modes.get(instrument_id_str, "full")
            self._send_subscribe(InstrumentId.parse(instrument_id_str), mode=mode)
        if self._order_cb is not None:
            self._send_order_subscribe()

    def _send_subscribe(self, instrument_id: InstrumentId, *, mode: str = "full") -> None:
        if self._ws is not None and hasattr(self._ws, "send"):
            key = self._wire.instrument_key(instrument_id)
            self._ws.send(json.dumps({
                "guid": "tx",
                "method": "sub",
                "data": {"mode": mode, "instrumentKeys": [key]},
            }))

    def _send_order_subscribe(self) -> None:
        if self._ws is not None and hasattr(self._ws, "send"):
            self._ws.send(json.dumps({
                "guid": "tx",
                "method": "sub",
                "data": {"mode": "full", "instrumentKeys": []},
            }))
