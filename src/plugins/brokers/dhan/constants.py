"""Canonical Dhan protocol and market-data capability values."""

from __future__ import annotations

DHAN_DEFAULT_BASE_URL = "https://api.dhan.co/v2"
DHAN_DEFAULT_GENERATE_TOKEN_URL = "https://auth.dhan.co/app/generateAccessToken"
DHAN_DEFAULT_WS_URL = "wss://api-feed.dhan.co"
DHAN_DEPTH_20_URL = "wss://depth-api-feed.dhan.co/twentydepth"
DHAN_DEPTH_200_URL = "wss://full-depth-api.dhan.co/twohundreddepth"

DHAN_DEPTH_20_LEVELS = 20
DHAN_DEPTH_20_MAX_INSTRUMENTS = 50
DHAN_DEPTH_200_LEVELS = 200
DHAN_DEPTH_200_MAX_INSTRUMENTS = 1
DHAN_MAX_BATCH_SIZE = 1000

# Dhan wire segment identifiers are provider protocol values. The canonical
# domain exchange remains ExchangeId; this projection is the only provider
# mapping consumed by wire/order/data code.
DHAN_SEGMENT_BY_EXCHANGE: dict[str, str] = {
    "NSE": "NSE_EQ",
    "NFO": "NSE_FNO",
    "BFO": "BSE_FNO",
    "MCX": "MCX_COMM",
    "NSE_COMM": "NSE_COMM",
    "BSE": "BSE_EQ",
    "CDS": "NSE_CURRENCY",
    "BCD": "BSE_CURRENCY",
    "IDX": "IDX_I",
    "INDEX": "IDX_I",
}
