"""Upstox connection settings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from plugins.brokers.upstox.constants import (
    UPSTOX_DEFAULT_BASE_HFT_URL,
    UPSTOX_DEFAULT_BASE_URL,
    UPSTOX_DEFAULT_BASE_V3_URL,
    UPSTOX_DEFAULT_FEED_AUTHORIZE_URL,
    UPSTOX_DEFAULT_PORTFOLIO_STREAM_AUTHORIZE_URL,
    UPSTOX_DEFAULT_TOKEN_URL,
    UPSTOX_DEFAULT_WS_URL,
)

# Share src runtime/ token + cooldown (probe-before-mint across v1/v2)
_REPO_RUNTIME = Path(__file__).resolve().parents[5] / "runtime"


@dataclass
class UpstoxConfig:
    client_id: str = ""
    client_secret: str = ""
    access_token: str = ""
    refresh_token: str = ""
    mobile: str = ""
    pin: str = ""
    totp_secret: str = ""
    redirect_uri: str = "http://localhost:3000"
    base_url: str = UPSTOX_DEFAULT_BASE_URL
    base_hft: str = UPSTOX_DEFAULT_BASE_HFT_URL
    # Same host as base_url but v3 — used only by the couple of endpoints the
    # real API serves on api.upstox.com/v3 (funds, GTT list): NOT the HFT host.
    base_v3: str = UPSTOX_DEFAULT_BASE_V3_URL
    token_url: str = UPSTOX_DEFAULT_TOKEN_URL
    # ws_url is a legacy static fallback — the real v3 feed is a dynamically
    # authorized URL (see feed_authorize_url) issued fresh per connection.
    ws_url: str = UPSTOX_DEFAULT_WS_URL
    feed_authorize_url: str = UPSTOX_DEFAULT_FEED_AUTHORIZE_URL
    # Order/position/holding/GTT update stream — separate socket from the
    # market-data feed above (never mixed into its binary frames).
    portfolio_stream_authorize_url: str = UPSTOX_DEFAULT_PORTFOLIO_STREAM_AUTHORIZE_URL
    token_path: Path = field(default_factory=lambda: _REPO_RUNTIME / "upstox-token-state.json")
    cooldown_path: Path = field(default_factory=lambda: _REPO_RUNTIME / "upstox-totp-cooldown.json")
    # OAuth proactive refresh only — TOTP must never mint early (src allow_proactive=False)
    refresh_buffer_seconds: float = 30 * 60
    # Safety gate — live order placement refused unless explicitly enabled
    allow_live_orders: bool = False

    @classmethod
    def from_env(cls) -> UpstoxConfig:
        # LIVE TOTP apps usually register API_KEY as OAuth client_id
        client_id = os.environ.get("UPSTOX_API_KEY") or os.environ.get("UPSTOX_CLIENT_ID", "")
        client_secret = os.environ.get("UPSTOX_API_SECRET") or os.environ.get(
            "UPSTOX_CLIENT_SECRET", ""
        )
        return cls(
            client_id=client_id,
            client_secret=client_secret,
            access_token=os.environ.get("UPSTOX_ACCESS_TOKEN", ""),
            refresh_token=os.environ.get("UPSTOX_REFRESH_TOKEN", ""),
            mobile=os.environ.get("UPSTOX_MOBILE", ""),
            pin=os.environ.get("UPSTOX_PIN", ""),
            totp_secret=os.environ.get("UPSTOX_TOTP_SECRET", ""),
            redirect_uri=os.environ.get("UPSTOX_REDIRECT_URI", "http://localhost:3000"),
            base_url=os.environ.get("UPSTOX_BASE_URL", UPSTOX_DEFAULT_BASE_URL),
            base_hft=os.environ.get("UPSTOX_HFT_BASE_URL", UPSTOX_DEFAULT_BASE_HFT_URL),
            base_v3=os.environ.get("UPSTOX_V3_BASE_URL", UPSTOX_DEFAULT_BASE_V3_URL),
            feed_authorize_url=os.environ.get(
                "UPSTOX_FEED_AUTHORIZE_URL", UPSTOX_DEFAULT_FEED_AUTHORIZE_URL
            ),
            token_path=Path(
                os.environ.get("UPSTOX_TOKEN_PATH", str(_REPO_RUNTIME / "upstox-token-state.json"))
            ),
            cooldown_path=Path(
                os.environ.get(
                    "UPSTOX_COOLDOWN_PATH", str(_REPO_RUNTIME / "upstox-totp-cooldown.json")
                )
            ),
            allow_live_orders=os.environ.get("UPSTOX_ALLOW_LIVE_ORDERS", "").strip().lower()
            in {"1", "true", "yes", "on"},
        )

    @property
    def has_totp(self) -> bool:
        return bool(self.mobile and self.pin and self.totp_secret and self.client_id)
