"""Broker-neutral requests for derivative discovery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from domain.enums import ExchangeId, OptionType


@dataclass(frozen=True, slots=True)
class ExpirySelection:
    underlying_symbol: str
    exchange: ExchangeId
    expiry_offset: int = 0

    def __post_init__(self) -> None:
        if self.expiry_offset < 0:
            raise ValueError("expiry_offset must be non-negative")


@dataclass(frozen=True, slots=True)
class StrikeSelectionRequest:
    underlying_symbol: str
    exchange: ExchangeId
    expiry_date: date
    option_type: OptionType
    distance_from_atm: int = 0


@dataclass(frozen=True, slots=True)
class OptionChainRequest:
    underlying_symbol: str
    exchange: ExchangeId
    expiry_date: date
    strike_count: int = 10

    def __post_init__(self) -> None:
        if self.strike_count <= 0:
            raise ValueError("strike_count must be greater than zero")
