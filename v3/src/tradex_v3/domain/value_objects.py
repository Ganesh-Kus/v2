"""Canonical v3 value objects.

Per 08-api-decisions.md: D-7 consolidates timeframes into a single ``Timeframe``
StrEnum (in :mod:`tradex_v3.domain.enums`); D-10 requires ``to_dict()`` /
``from_dict()`` on all domain objects.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from tradex_v3.domain.enums import ExchangeId
from tradex_v3.domain.serialization import from_dict, to_dict


def _normalize_symbol(value: str) -> str:
    return value.strip().upper()


@dataclass(frozen=True, slots=True)
class InstrumentId:
    exchange: str
    underlying: str
    expiry: date | None = None
    strike: Decimal | None = None
    right: str | None = None

    VALID_EXCHANGES = {item.value for item in ExchangeId}
    VALID_RIGHTS = {"CE", "PE", "FUT"}

    def __post_init__(self) -> None:
        exchange = self.exchange.strip().upper()
        if exchange not in self.VALID_EXCHANGES:
            raise ValueError(f"Invalid exchange: {self.exchange!r}")
        object.__setattr__(self, "exchange", exchange)
        object.__setattr__(self, "underlying", _normalize_symbol(self.underlying))
        if self.strike is not None and not isinstance(self.strike, Decimal):
            object.__setattr__(self, "strike", Decimal(str(self.strike)))
        if self.right is not None:
            right = self.right.strip().upper()
            if right not in self.VALID_RIGHTS:
                raise ValueError(f"Invalid right: {self.right!r}")
            object.__setattr__(self, "right", right)

    @classmethod
    def equity(cls, exchange: str, symbol: str) -> InstrumentId:
        return cls(exchange=exchange, underlying=symbol)

    @classmethod
    def future(cls, exchange: str, underlying: str, expiry: date) -> InstrumentId:
        return cls(exchange=exchange, underlying=underlying, expiry=expiry, right="FUT")

    @classmethod
    def option(
        cls,
        exchange: str,
        underlying: str,
        expiry: date,
        strike: Decimal | float,
        right: str,
    ) -> InstrumentId:
        return cls(
            exchange=exchange, underlying=underlying, expiry=expiry, strike=strike, right=right
        )

    @classmethod
    def parse(cls, value: str) -> InstrumentId:
        parts = value.strip().split(":")
        if len(parts) < 2:
            raise ValueError(f"Invalid InstrumentId format: {value!r}")
        exchange = parts[0].upper()
        underlying = parts[1].upper()
        expiry: date | None = None
        strike: Decimal | None = None
        right: str | None = None
        if len(parts) >= 3 and parts[2]:
            if parts[2].upper() == "FUT":
                right = "FUT"
            elif len(parts[2]) == 8:
                try:
                    expiry = datetime.strptime(parts[2], "%Y%m%d").date()
                except ValueError as exc:
                    raise ValueError(f"Invalid InstrumentId format: {value!r}") from exc
            else:
                # A 3-part id's third segment must be "FUT" or an 8-digit date.
                # Anything else (e.g. "NFO:NIFTY:baddate") is malformed — never
                # silently degrade to a plain equity-like id.
                raise ValueError(f"Invalid InstrumentId format: {value!r}")
        if len(parts) >= 4 and parts[3]:
            if parts[3].upper() in cls.VALID_RIGHTS:
                # A right marker directly after the expiry (e.g. the canonical
                # str() of a Future: NFO:NIFTY:20260730:FUT) — not a strike.
                right = parts[3].upper()
            else:
                try:
                    strike = Decimal(parts[3])
                except (TypeError, ValueError, InvalidOperation) as exc:
                    raise ValueError(f"Invalid InstrumentId format: {value!r}") from exc
        if len(parts) >= 5 and parts[4]:
            right = parts[4].upper()
        if expiry and right is None:
            right = "FUT"
        return cls(
            exchange=exchange, underlying=underlying, expiry=expiry, strike=strike, right=right
        )

    @property
    def display_symbol(self) -> str:
        if self.right == "FUT":
            if self.expiry is None:
                return self.underlying
            return f"{self.underlying} {self.expiry:%d %b} FUT"
        if self.right in {"CE", "PE"} and self.strike is not None:
            return f"{self.underlying} {self.expiry:%d %b} {int(self.strike)} {self.right}"
        return self.underlying

    def __str__(self) -> str:
        parts = [self.exchange, self.underlying]
        if self.expiry is not None:
            parts.append(self.expiry.strftime("%Y%m%d"))
        if self.strike is not None:
            parts.append(
                str(int(self.strike))
                if self.strike == self.strike.to_integral_value()
                else str(self.strike)
            )
        if self.right is not None:
            parts.append(self.right)
        return ":".join(parts)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, InstrumentId):
            return NotImplemented
        return (
            self.exchange,
            self.underlying,
            self.expiry,
            self.strike,
            self.right,
        ) == (
            other.exchange,
            other.underlying,
            other.expiry,
            other.strike,
            other.right,
        )

    def __hash__(self) -> int:
        return hash((self.exchange, self.underlying, self.expiry, self.strike, self.right))

    def to_dict(self) -> dict[str, object]:
        return to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> InstrumentId:
        return from_dict(cls, data)


@dataclass(frozen=True, slots=True)
class OrderId:
    value: str

    def to_dict(self) -> dict[str, object]:
        return to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> OrderId:
        return from_dict(cls, data)


@dataclass(frozen=True, slots=True)
class AccountId:
    value: str

    def to_dict(self) -> dict[str, object]:
        return to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> AccountId:
        return from_dict(cls, data)


@dataclass(frozen=True, slots=True)
class CorrelationId:
    value: UUID | str

    def to_dict(self) -> dict[str, object]:
        return to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> CorrelationId:
        return from_dict(cls, data)


@dataclass(frozen=True, slots=True)
class Price:
    value: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.value, Decimal):
            raise TypeError("Price.value must be Decimal")

    def to_dict(self) -> dict[str, object]:
        return to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Price:
        return from_dict(cls, data)


@dataclass(frozen=True, slots=True)
class Quantity:
    value: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.value, Decimal):
            raise TypeError("Quantity.value must be Decimal")

    def to_dict(self) -> dict[str, object]:
        return to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Quantity:
        return from_dict(cls, data)


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal
    currency: str = "INR"

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Decimal):
            raise TypeError("Money.amount must be Decimal")

    def to_dict(self) -> dict[str, object]:
        return to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Money:
        return from_dict(cls, data)


@dataclass(frozen=True, slots=True)
class ProviderMetadata:
    """Opaque provider-native diagnostics. Never business data (D-10/FDS 4.3)."""

    provider: str
    native_id: str | None = None
    raw: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> ProviderMetadata:
        return from_dict(cls, data)


__all__ = [
    "AccountId",
    "CorrelationId",
    "InstrumentId",
    "Money",
    "OrderId",
    "Price",
    "ProviderMetadata",
    "Quantity",
]
