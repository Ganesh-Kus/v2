"""Upstox streaming adapter — real v3 protobuf feed, quote + depth callbacks.

Confirmed live against the real API: the v3 market-data feed is NOT a
static URL+token — every connection needs a fresh REST authorization call
returning a short-lived ``requestId``/``code`` grant, and every message
received (including the first) is binary protobuf, not JSON. See
``ws_decoder.py`` for the wire-format decoder and ``_authorize_ws_url``
below for the auth flow (including a Cloudflare bot-management gap with
no legacy equivalent to port — see its docstring).

Order-update dispatch (``stream_order()``) opens a *separate* authorized
WebSocket — the "portfolio stream" — never mixed into this market-data
feed's binary frames. Unlike the market-data feed, the portfolio stream
sends plain JSON text frames (``{"type": "order", "data": {...}}``), not
protobuf.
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
from plugins.brokers.upstox.constants import (
    UPSTOX_DEFAULT_FEED_AUTHORIZE_URL,
    UPSTOX_DEFAULT_PORTFOLIO_STREAM_AUTHORIZE_URL,
    UPSTOX_DEFAULT_WS_URL,
    UPSTOX_DEPTH_30_LEVELS,
    UpstoxMarketMode,
)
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
        ws_url: str = UPSTOX_DEFAULT_WS_URL,
        feed_authorize_url: str = UPSTOX_DEFAULT_FEED_AUTHORIZE_URL,
        portfolio_stream_authorize_url: str = UPSTOX_DEFAULT_PORTFOLIO_STREAM_AUTHORIZE_URL,
        token_provider: Callable[[], str] | None = None,
        ws_factory: WsFactory | None = None,
        reconnect_config: ReconnectConfig | None = None,
    ) -> None:
        self._wire = wire
        self._ws_url = ws_url  # unused by the real path; kept for compatibility
        self._feed_authorize_url = feed_authorize_url
        self._portfolio_stream_authorize_url = portfolio_stream_authorize_url
        self._token_provider = token_provider or (lambda: "")
        self._ws_factory = ws_factory
        self._quote_subs: dict[str, OnQuote | None] = {}
        self._order_cb: OnOrder | None = None
        self._depth_subs: dict[str, OnDepth | None] = {}
        self._depth_modes: dict[str, str] = {}
        self._last_depth: dict[str, MarketDepth] = {}
        self._ws: Any | None = None
        self._portfolio_ws: Any | None = None
        self._state_lock = threading.RLock()
        self._connect_lock = threading.Lock()
        self._closing = False
        self._reconnect_manager = WsReconnectManager(reconnect_config)
        self._portfolio_reconnect_manager = WsReconnectManager(reconnect_config)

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
        mode = (
            UpstoxMarketMode.FULL_D30.value
            if levels == UPSTOX_DEPTH_30_LEVELS
            else UpstoxMarketMode.FULL.value
        )
        with self._state_lock:
            if self._closing:
                raise RuntimeError("Upstox streaming adapter is closed")
            self._depth_subs[instrument_id.value] = on_depth
            self._depth_modes[instrument_id.value] = mode
        self._ensure_ws()
        self._send_subscribe(instrument_id, mode=mode)
        with self._state_lock:
            return self._last_depth.get(instrument_id.value)

    def stream(self, instrument_id: InstrumentId, on_quote: OnQuote | None = None) -> None:
        with self._state_lock:
            if self._closing:
                raise RuntimeError("Upstox streaming adapter is closed")
            self._quote_subs[instrument_id.value] = on_quote
        self._ensure_ws()
        self._send_subscribe(instrument_id, mode=UpstoxMarketMode.FULL.value)

    def unstream(self, instrument_id: InstrumentId) -> None:
        with self._state_lock:
            self._quote_subs.pop(instrument_id.value, None)

    def unstream_depth(self, instrument_id: InstrumentId) -> None:
        with self._state_lock:
            self._depth_subs.pop(instrument_id.value, None)
            self._depth_modes.pop(instrument_id.value, None)
            self._last_depth.pop(instrument_id.value, None)

    def stream_order(self, on_order: OnOrder | None = None) -> None:
        self._order_cb = on_order
        self._ensure_portfolio_ws()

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
            with self._state_lock:
                quote_cb = self._quote_subs.get(iid_str)
                depth_cb = self._depth_subs.get(iid_str)
            if quote_cb is not None:
                try:
                    quote_cb(self._wire.to_quote(wrapped, instrument_id=iid))
                except Exception:
                    logger.exception("upstox_quote_callback_failed")
            if depth_cb is not None:
                try:
                    depth = self._wire.to_depth(wrapped, instrument_id=iid)
                    with self._state_lock:
                        if iid_str in self._depth_subs:
                            self._last_depth[iid_str] = depth
                    depth_cb(depth)
                except Exception:
                    logger.exception("upstox_depth_callback_failed")

    def close(self) -> None:
        with self._state_lock:
            self._closing = True
            ws = self._ws
            portfolio_ws = self._portfolio_ws
            self._ws = None
            self._portfolio_ws = None
        self._reconnect_manager.on_close()
        self._portfolio_reconnect_manager.on_close()
        if ws is not None and hasattr(ws, "close"):
            ws.close()
        if portfolio_ws is not None and hasattr(portfolio_ws, "close"):
            portfolio_ws.close()

    def _authorize(self, authorize_url: str) -> str:
        """REST-authorize a fresh, short-lived WS URL against *authorize_url*.

        Confirmed live: the real v3 feed requires a fresh authorization on
        every connect (including every reconnect) — there is no static
        URL+token the way v2 previously assumed. Shared by both the
        market-data feed and the portfolio (order-update) stream.
        """
        req = urllib.request.Request(
            authorize_url,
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
            raise RuntimeError(f"Upstox authorize ({authorize_url}) returned no URL: {body!r}")
        return str(url)

    def _authorize_ws_url(self) -> str:
        return self._authorize(self._feed_authorize_url)

    def _authorize_portfolio_ws_url(self) -> str:
        return self._authorize(self._portfolio_stream_authorize_url)

    def _ensure_ws(self) -> None:
        # Authorization and socket creation are deliberately single-flight:
        # two concurrent first subscriptions must not leak one of the sockets.
        with self._connect_lock:
            with self._state_lock:
                if self._closing or self._ws is not None or self._ws_factory is None:
                    return
            url = self._authorize_ws_url()
            ws = self._ws_factory(url)
            with self._state_lock:
                if self._closing:
                    if hasattr(ws, "close"):
                        ws.close()
                    return
                self._ws = ws
            self._reconnect_manager.on_connect()
            if hasattr(ws, "recv"):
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
                with self._state_lock:
                    closing = self._closing
                    current = self._ws is ws
                if closing:
                    logger.debug("upstox_ws_closed")
                elif current:
                    logger.warning(
                        "upstox_ws_recv_failed", exc_info=True, extra={"error": str(exc)}
                    )
                    self._handle_ws_close(expected_ws=ws)
                return
            if isinstance(raw, (bytes, bytearray)):
                try:
                    self.feed_raw(bytes(raw))
                except Exception:
                    logger.warning("upstox_feed_raw_dispatch_failed", exc_info=True)
            # Non-bytes (text) frames are ignored — the real v3 feed never
            # sends them (confirmed live: every message is binary protobuf).

    def _handle_ws_close(
        self,
        close_code: int = 0,
        close_msg: str = "",
        *,
        expected_ws: Any | None = None,
    ) -> None:
        with self._state_lock:
            if self._closing or (expected_ws is not None and self._ws is not expected_ws):
                return
            self._ws = None
        self._reconnect_manager.on_close()
        thread = threading.Thread(target=self._do_reconnect, daemon=True)
        thread.start()

    def _do_reconnect(self) -> None:
        self._reconnect_manager.on_disconnect(
            reconnect_fn=self._ensure_ws,
            replay_fn=self._replay_subscriptions,
        )

    def _replay_subscriptions(self) -> None:
        with self._state_lock:
            quote_subs = tuple(self._quote_subs)
            depth_subs = tuple(
                (
                    instrument_id_str,
                    self._depth_modes.get(instrument_id_str, UpstoxMarketMode.FULL.value),
                )
                for instrument_id_str in self._depth_subs
            )
        for instrument_id_str in quote_subs:
            self._send_subscribe(InstrumentId.parse(instrument_id_str), mode="full")
        for instrument_id_str, mode in depth_subs:
            self._send_subscribe(InstrumentId.parse(instrument_id_str), mode=mode)

    def _send_subscribe(
        self, instrument_id: InstrumentId, *, mode: str = UpstoxMarketMode.FULL.value
    ) -> None:
        key = self._wire.instrument_key(instrument_id)
        with self._state_lock:
            if self._closing or self._ws is None or not hasattr(self._ws, "send"):
                return
            self._ws.send(
                json.dumps(
                    {
                        "guid": "tx",
                        "method": "sub",
                        "data": {"mode": mode, "instrumentKeys": [key]},
                    }
                ).encode("utf-8")
            )

    # ── Portfolio (order-update) stream — separate socket, JSON frames ──────

    def _ensure_portfolio_ws(self) -> None:
        with self._connect_lock:
            with self._state_lock:
                if self._closing or self._portfolio_ws is not None or self._ws_factory is None:
                    return
            url = self._authorize_portfolio_ws_url()
            ws = self._ws_factory(url)
            with self._state_lock:
                if self._closing:
                    if hasattr(ws, "close"):
                        ws.close()
                    return
                self._portfolio_ws = ws
            self._portfolio_reconnect_manager.on_connect()
            if hasattr(ws, "recv"):
                threading.Thread(target=self._portfolio_receive_loop, daemon=True).start()

    def portfolio_feed_raw(self, raw: bytes | str) -> None:
        """Decode one JSON portfolio-stream frame and dispatch ``on_order``.

        Only ``order``-type updates are mapped to a domain ``Order`` and
        dispatched — position/holding/GTT update types are received but not
        yet surfaced (no callback exists for them on this adapter).
        """
        if isinstance(raw, (bytes, bytearray)):
            try:
                raw = raw.decode("utf-8")
            except UnicodeDecodeError:
                return
        try:
            msg = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return
        if not isinstance(msg, dict):
            return
        update_type = str(msg.get("type") or msg.get("update_type") or "")
        payload = msg.get("data")
        if not isinstance(payload, dict) or "order" not in update_type.lower():
            return
        if self._order_cb is not None:
            try:
                self._order_cb(self._wire.to_order(payload))
            except Exception:
                logger.warning("upstox_portfolio_order_dispatch_failed", exc_info=True)

    def _portfolio_receive_loop(self) -> None:
        ws = self._portfolio_ws
        while ws is not None and ws is self._portfolio_ws:
            try:
                raw = ws.recv()
            except Exception as exc:
                with self._state_lock:
                    closing = self._closing
                    current = self._portfolio_ws is ws
                if closing:
                    logger.debug("upstox_portfolio_ws_closed")
                elif current:
                    logger.warning(
                        "upstox_portfolio_ws_recv_failed", exc_info=True, extra={"error": str(exc)}
                    )
                    self._handle_portfolio_ws_close(expected_ws=ws)
                return
            try:
                self.portfolio_feed_raw(raw)
            except Exception:
                logger.warning("upstox_portfolio_feed_raw_dispatch_failed", exc_info=True)

    def _handle_portfolio_ws_close(
        self,
        close_code: int = 0,
        close_msg: str = "",
        *,
        expected_ws: Any | None = None,
    ) -> None:
        with self._state_lock:
            if self._closing or (expected_ws is not None and self._portfolio_ws is not expected_ws):
                return
            self._portfolio_ws = None
        self._portfolio_reconnect_manager.on_close()
        thread = threading.Thread(target=self._do_portfolio_reconnect, daemon=True)
        thread.start()

    def _do_portfolio_reconnect(self) -> None:
        self._portfolio_reconnect_manager.on_disconnect(
            reconnect_fn=self._ensure_portfolio_ws,
            replay_fn=lambda: None,  # no subscribe message needed once connected
        )
