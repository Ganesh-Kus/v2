"""Dhan connection settings — credentials from env or explicit ctor."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from plugins.brokers.common.constants import DEFAULT_TOKEN_TTL_SECONDS

# src/.../dhan/config.py → parents[4] = repository root
_REPO_ROOT = Path(__file__).resolve().parents[4]
_REPO_RUNTIME = _REPO_ROOT / "runtime"


def _path_from_env(value: str | None, default: Path) -> Path:
    """Resolve relative env paths from the repository, not the process cwd."""
    if not value or not value.strip():
        return default
    path = Path(value.strip()).expanduser()
    return path if path.is_absolute() else (_REPO_ROOT / path).resolve()


@dataclass
class DhanConfig:
    client_id: str = ""
    access_token: str = ""
    pin: str = ""
    totp_secret: str = ""
    base_url: str = "https://api.dhan.co/v2"
    generate_token_url: str = "https://auth.dhan.co/app/generateAccessToken"
    ws_url: str = "wss://api-feed.dhan.co"
    # Dedicated depth-feed endpoints (not used for regular quote/LTP).
    # Depth-20 shares one connection across up to 50 instruments.
    # Depth-200 uses one connection per instrument.
    depth_20_url: str = "wss://depth-api-feed.dhan.co/twentydepth"
    depth_200_url: str = "wss://full-depth-api.dhan.co/twohundreddepth"
    token_path: Path = field(default_factory=lambda: _REPO_RUNTIME / "dhan-token-state.json")
    cooldown_path: Path = field(
        default_factory=lambda: _REPO_RUNTIME / "dhan-totp-cooldown.json"
    )
    token_ttl_seconds: float = DEFAULT_TOKEN_TTL_SECONDS
    refresh_buffer_seconds: float = 300  # 5 minutes before expiry, trigger proactive refresh
    # Safety gate — live order placement refused unless explicitly enabled
    allow_live_orders: bool = False

    @classmethod
    def from_env(cls) -> DhanConfig:
        return cls(
            client_id=os.environ.get("DHAN_CLIENT_ID", ""),
            access_token=os.environ.get("DHAN_ACCESS_TOKEN", ""),
            pin=os.environ.get("DHAN_PIN", ""),
            totp_secret=os.environ.get("DHAN_TOTP_SECRET", ""),
            base_url=os.environ.get("DHAN_BASE_URL", "https://api.dhan.co/v2"),
            generate_token_url=os.environ.get(
                "DHAN_GENERATE_TOKEN_URL",
                "https://auth.dhan.co/app/generateAccessToken",
            ),
            ws_url=os.environ.get("DHAN_WS_URL", "wss://api-feed.dhan.co"),
            depth_20_url=os.environ.get(
                "DHAN_DEPTH_20_URL", "wss://depth-api-feed.dhan.co/twentydepth"
            ),
            depth_200_url=os.environ.get(
                "DHAN_DEPTH_200_URL",
                "wss://full-depth-api.dhan.co/twohundreddepth",
            ),
            token_path=_path_from_env(
                os.environ.get("DHAN_TOKEN_PATH"),
                _REPO_RUNTIME / "dhan-token-state.json",
            ),
            cooldown_path=_path_from_env(
                os.environ.get("DHAN_COOLDOWN_PATH"),
                _REPO_RUNTIME / "dhan-totp-cooldown.json",
            ),
            allow_live_orders=os.environ.get("DHAN_ALLOW_LIVE_ORDERS", "").strip().lower()
            in {"1", "true", "yes", "on"},
        )

    @property
    def has_totp(self) -> bool:
        return bool(self.client_id and self.pin and self.totp_secret)
