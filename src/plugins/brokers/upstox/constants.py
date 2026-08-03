"""Canonical Upstox protocol and market-data capability values."""

from __future__ import annotations

from enum import StrEnum

UPSTOX_DEFAULT_BASE_URL = "https://api.upstox.com/v2"
UPSTOX_DEFAULT_BASE_HFT_URL = "https://api-hft.upstox.com/v3"
UPSTOX_DEFAULT_BASE_V3_URL = "https://api.upstox.com/v3"
UPSTOX_DEFAULT_TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
UPSTOX_DEFAULT_WS_URL = "wss://api.upstox.com/v2/feed/market-data-feed"
UPSTOX_DEFAULT_FEED_AUTHORIZE_URL = "https://api.upstox.com/v3/feed/market-data-feed/authorize"
UPSTOX_DEFAULT_PORTFOLIO_STREAM_AUTHORIZE_URL = (
    "https://api.upstox.com/v2/feed/portfolio-stream-feed/authorize"
)

UPSTOX_DEPTH_20_LEVELS = 20
UPSTOX_DEPTH_30_LEVELS = 30
UPSTOX_MAX_BATCH_SIZE = 500


class UpstoxMarketMode(StrEnum):
    """Upstox v3 market-data subscription modes."""

    FULL = "full"
    FULL_D30 = "full_d30"


UPSTOX_SEGMENT_BY_EXCHANGE: dict[str, str] = {
    "NSE": "NSE_EQ",
    "NFO": "NSE_FO",
    "BFO": "BSE_FO",
    "MCX": "MCX_FO",
    "BSE": "BSE_EQ",
    "CDS": "NCD_FO",
    "BCD": "BCD_FO",
    "IDX": "NSE_INDEX",
}

# Order/history APIs use a distinct MCX futures segment. Keep this projection
# separate from the market-feed mapping above, where MCX_FO is the wire key.
UPSTOX_ORDER_SEGMENT_BY_EXCHANGE: dict[str, str] = {
    **UPSTOX_SEGMENT_BY_EXCHANGE,
    "MCX": "MCX_FUT",
}
