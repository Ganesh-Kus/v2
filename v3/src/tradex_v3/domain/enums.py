"""Canonical v3 enums.

Consolidated per 08-api-decisions.md D-7 (single ``Timeframe`` StrEnum) and
05-framework-sdk-design.md §7.3 (order lifecycle states NEW/ACK).
"""

from __future__ import annotations

from enum import StrEnum


class OrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"
    STOP_LIMIT = "STOP_LIMIT"


class OrderStatus(StrEnum):
    # FDS 05 §7.3 lifecycle: NEW -> PENDING -> ACK -> PARTIALLY_FILLED -> FILLED
    # -> CANCELLED -> REJECTED
    NEW = "NEW"
    PENDING = "PENDING"
    ACK = "ACK"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    # Aliases/terminal states carried from the v3 skeleton; reconciled per P-1.
    SUBMITTED = "SUBMITTED"
    UNKNOWN = "UNKNOWN"


class TimeInForce(StrEnum):
    DAY = "DAY"
    IOC = "IOC"
    GTC = "GTC"


class ProductType(StrEnum):
    INTRADAY = "INTRADAY"
    DELIVERY = "DELIVERY"
    MARGIN = "MARGIN"
    MTF = "MTF"
    COVER_ORDER = "COVER_ORDER"


class AssetClass(StrEnum):
    EQUITY = "EQUITY"
    INDEX = "INDEX"
    FUTURE = "FUTURE"
    OPTION = "OPTION"
    CURRENCY = "CURRENCY"
    COMMODITY = "COMMODITY"
    ETF = "ETF"
    SPOT = "SPOT"


class ExchangeId(StrEnum):
    NSE = "NSE"
    BSE = "BSE"
    NFO = "NFO"
    BFO = "BFO"
    MCX = "MCX"
    CDS = "CDS"
    IDX = "IDX"


class InstrumentType(StrEnum):
    EQUITY = "EQUITY"
    INDEX = "INDEX"
    FUTURE = "FUTURE"
    OPTION = "OPTION"
    CURRENCY = "CURRENCY"
    COMMODITY = "COMMODITY"
    ETF = "ETF"


class BrokerId(StrEnum):
    DHAN = "DHAN"
    UPSTOX = "UPSTOX"
    PAPER = "PAPER"
    REPLAY = "REPLAY"


class Timeframe(StrEnum):
    """Single canonical timeframe type (D-7)."""

    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    D1 = "1d"
    W1 = "1w"


__all__ = [
    "AssetClass",
    "BrokerId",
    "ExchangeId",
    "InstrumentType",
    "OrderSide",
    "OrderStatus",
    "OrderType",
    "ProductType",
    "TimeInForce",
    "Timeframe",
]
