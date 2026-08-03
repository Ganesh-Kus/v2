"""DhanConnection — owns auth, transport, rate limiter, sub-adapters."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from domain.ports.types import BrokerSnapshot
from plugins.brokers.common.liveness import ConnectionLiveness
from plugins.brokers.common.master_lifecycle import InstrumentRefreshScheduler
from plugins.brokers.common.rate_limit import limiter_from_profile
from plugins.brokers.common.token_lifecycle import TokenRefreshScheduler
from plugins.brokers.common.transport import (
    BaseTransport,
    HttpTransport,
    default_circuit_breaker_config,
    default_retry_config,
)
from plugins.brokers.dhan.adapters import (
    DhanDepthFeedAdapter,
    DhanInstrumentAdapter,
    DhanMarketDataAdapter,
    DhanOptionsAdapter,
    DhanOrdersAdapter,
    DhanPortfolioAdapter,
    DhanStreamingAdapter,
)
from plugins.brokers.dhan.auth import DhanTokenManager
from plugins.brokers.dhan.config import DhanConfig
from plugins.brokers.dhan.constants import (
    DHAN_DEPTH_20_LEVELS,
    DHAN_DEPTH_20_MAX_INSTRUMENTS,
    DHAN_DEPTH_200_LEVELS,
    DHAN_DEPTH_200_MAX_INSTRUMENTS,
)
from plugins.brokers.dhan.wire import DhanWire


class DhanConnection(ConnectionLiveness):
    def __init__(
        self,
        config: DhanConfig | None = None,
        transport: BaseTransport | None = None,
        token_manager: DhanTokenManager | None = None,
        ws_factory: Callable[[str], Any] | None = None,
        rate_limit_profile: Any | None = None,
    ) -> None:
        self.config = config or DhanConfig()
        self.wire = DhanWire(client_id=self.config.client_id)
        self._tokens = token_manager or DhanTokenManager(self.config)
        self._scheduler = TokenRefreshScheduler(
            "dhan",
            self._tokens,
            broadcast=self._tokens._broadcast,
            interval_seconds=300.0,
        )
        # Daily instrument-master refresh (tokenless CDN; best-effort). Starts
        # with connect(); keeps the on-disk cache fresh without a gateway call.
        self._instrument_scheduler = InstrumentRefreshScheduler("dhan", self)
        # Rate limits sourced from RateLimitProfile when provided;
        # limiter_from_profile falls back to the DHAN table constants otherwise.
        self._limiter = limiter_from_profile("dhan", rate_limit_profile)
        if transport is not None:
            self.transport = transport
        else:
            self.transport = HttpTransport(
                base_url=self.config.base_url,
                limiter=self._limiter,
                token_provider=self._tokens.ensure_token,
                # Dhan uses access-token + client-id headers (not Bearer)
                auth_header="access-token",
                auth_prefix="",
                extra_headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "client-id": self.config.client_id,
                },
                circuit_breaker_config=default_circuit_breaker_config(),
                retry_config=default_retry_config(),
                on_auth_failure=self._reauth_on_401,
            )
        self.orders = DhanOrdersAdapter(self.transport, self.wire)
        self.market_data = DhanMarketDataAdapter(self.transport, self.wire)
        self.portfolio = DhanPortfolioAdapter(self.transport, self.wire)
        self.instruments = DhanInstrumentAdapter(self.transport, self.wire)
        self.options = DhanOptionsAdapter(self.transport, self.wire)
        self.streaming = DhanStreamingAdapter(
            wire=self.wire,
            ws_url=self.config.ws_url,
            token_provider=self._tokens.ensure_token,
            client_id=self.config.client_id,
            ws_factory=ws_factory,
        )
        # Dedicated depth feeds — separate binary-WebSocket connections
        # (not the quote feed).  Depth-20 multiplexes up to 50 instruments
        # on one connection; depth-200 gets one connection per instrument.
        self.depth_20 = DhanDepthFeedAdapter(
            wire=self.wire,
            endpoint=self.config.depth_20_url,
            total_slots=DHAN_DEPTH_20_LEVELS,
            header_carries_security_id=True,
            max_instruments=DHAN_DEPTH_20_MAX_INSTRUMENTS,
            token_provider=self._tokens.ensure_token,
            client_id=self.config.client_id,
            ws_factory=ws_factory,
        )
        self.depth_200 = DhanDepthFeedAdapter(
            wire=self.wire,
            endpoint=self.config.depth_200_url,
            total_slots=DHAN_DEPTH_200_LEVELS,
            header_carries_security_id=False,
            max_instruments=DHAN_DEPTH_200_MAX_INSTRUMENTS,
            token_provider=self._tokens.ensure_token,
            client_id=self.config.client_id,
            ws_factory=ws_factory,
        )
        self._connected = False
        self._authenticated = False
        self._last_auth_error: Exception | None = None
        self._instruments_loaded = False
        self._instruments_lock = threading.Lock()

    def _reauth_on_401(self, rejected_token: str) -> bool:
        """Refresh only if the token that failed is still current."""
        try:
            self._tokens.ensure_token(rejected_token=rejected_token)
            return True
        except Exception:  # noqa: BLE001 — refresh failure ⇒ caller re-raises the original auth error
            return False

    def connect(self) -> None:
        self._connected = True
        self._scheduler.start()
        self._instrument_scheduler.start()

    def authenticate(self) -> bool:
        try:
            token = self._tokens.ensure_token()
            self._authenticated = bool(token)
            if not self._authenticated:
                return False
            try:
                self.portfolio.get_funds()
            except Exception as exc:
                msg = str(exc)
                if (
                    "401" in msg
                    or "400" in msg
                    or "DH-901" in msg
                    or "DH-906" in msg
                    or "Invalid_Authentication" in msg
                    or "Invalid Token" in msg
                ):
                    if not self.config.has_totp:
                        raise
                    try:
                        self._tokens.ensure_token(rejected_token=token)
                        self.portfolio.get_funds()
                    except Exception as refresh_exc:
                        # ponytail: if TOTP cooldown blocks refresh, surface original auth error
                        raise refresh_exc from exc
                else:
                    raise
            self._authenticated = True
            return True
        except Exception as exc:  # noqa: BLE001 — surface auth failure via return code + stored error
            self._last_auth_error = exc
            self._authenticated = False
            return False

    def disconnect(self) -> None:
        self._scheduler.stop()
        self._instrument_scheduler.stop()
        self.streaming.close()
        self.depth_20.close()
        self.depth_200.close()
        self._connected = False
        self._authenticated = False

    def load_instruments(self) -> None:
        self.instruments.load_instruments()

    def ensure_fresh(self, *, force_refresh: bool = False) -> None:
        """Lazy single-flight instrument load — safe to call on every gateway call.

        The first call (or any call with ``force_refresh=True``) downloads and
        registers the scrip master; subsequent calls are no-ops until the daily
        scheduler passes ``force_refresh=True``. Guarded by a lock so concurrent
        first calls don't double-download.
        """
        if not force_refresh and self._instruments_loaded:
            return
        with self._instruments_lock:
            # Re-check under lock: a racing thread may have loaded while we waited.
            if not force_refresh and self._instruments_loaded:
                return
            self.instruments.load_instruments(force_refresh=force_refresh)
            self._instruments_loaded = True

    def mass_status(self) -> BrokerSnapshot:
        return BrokerSnapshot(
            orders=self.orders.get_orderbook(),
            positions=self.portfolio.get_positions(),
            account=self.portfolio.get_funds(),
        )

    def token_status(self) -> dict[str, object]:
        """Token health for a liveness probe / warning before mid-session expiry."""
        return self._tokens.token_status()
