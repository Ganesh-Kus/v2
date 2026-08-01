"""Shared helpers for injectable provider API clients (F19/F20).

These helpers contain only provider-neutral domain reconstruction. Provider
modules own endpoint paths and native field names.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.domain.errors import (
    AuthenticationError,
    BrokerUnavailableError,
    InstrumentNotFoundError,
    OrderRejectedError,
    RateLimitError,
)
from tradex_v3.domain.instruments import Equity, Future, Index, Instrument, Option
from tradex_v3.domain.value_objects import InstrumentId, Price


def provider_key(registry: InstrumentRegistry, instrument_id: InstrumentId) -> str:
    key = registry.provider_key(instrument_id)
    if key is None:
        raise InstrumentNotFoundError(f"no provider key for {instrument_id}")
    return key


def instrument_from_id(instrument_id: InstrumentId) -> Instrument:
    if instrument_id.right in {"CE", "PE"} and instrument_id.expiry is not None:
        if instrument_id.strike is None:
            raise ValueError(f"option id has no strike: {instrument_id}")
        return Option.of(
            instrument_id.exchange,
            instrument_id.underlying,
            instrument_id.expiry,
            instrument_id.strike,
            instrument_id.right,
        )
    if instrument_id.right == "FUT" and instrument_id.expiry is not None:
        return Future.of(instrument_id.exchange, instrument_id.underlying, instrument_id.expiry)
    if instrument_id.exchange == "IDX":
        return Index.of(instrument_id.exchange, instrument_id.underlying)
    return Equity.of(instrument_id.exchange, instrument_id.underlying)


def resolve_instrument(
    registry: InstrumentRegistry,
    native_key: object,
) -> Instrument:
    key = str(native_key)
    instrument_id = registry.resolve(key)
    if instrument_id is None:
        raise InstrumentNotFoundError(f"unknown provider instrument key: {key!r}")
    return instrument_from_id(instrument_id)


def unwrap_data(payload: object) -> object:
    if isinstance(payload, Mapping) and "data" in payload:
        return payload["data"]
    return payload


def require_success(status: int, body: object, operation: str) -> object:
    if 200 <= status < 300:
        return body
    message = f"{operation} failed with HTTP {status}: {body!r}"
    if status in {401, 403}:
        raise AuthenticationError(message)
    if status == 429:
        raise RateLimitError(message)
    order_operation = operation.lower()
    if 400 <= status < 500 and any(
        action in order_operation for action in ("placement", "cancellation", "modification")
    ):
        raise OrderRejectedError(message)
    raise BrokerUnavailableError(message)


def as_decimal(value: object, default: str = "0") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    return Decimal(str(value))


def as_price(value: object, default: str = "0") -> Price:
    return Price(value=as_decimal(value, default))


def parse_timestamp(value: object, fallback: datetime) -> datetime:
    if value is None or value == "":
        return fallback
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=UTC)
    text = str(value)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.fromtimestamp(int(text), tz=UTC)
        except (ValueError, OSError, OverflowError):
            return fallback


def parse_date(value: object) -> date | None:
    if value is None or value == "":
        return None
    text = str(value)
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def first_mapping(value: object) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, list) and value and isinstance(value[0], Mapping):
        return value[0]
    return {}


__all__ = [
    "as_decimal",
    "as_price",
    "first_mapping",
    "instrument_from_id",
    "parse_date",
    "parse_timestamp",
    "provider_key",
    "require_success",
    "resolve_instrument",
    "unwrap_data",
]
