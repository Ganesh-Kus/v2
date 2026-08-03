"""Shared helpers for injectable provider API clients (F19/F20).

These helpers contain only provider-neutral domain reconstruction. Provider
modules own endpoint paths and native field names.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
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
from tradex_v3.infra.token_lifecycle import TokenLifecyclePort

# Business rejection codes/messages that mean the durable token is invalid
# (not a malformed request). Matched case-insensitively inside a provider body
# or an exception message; status-based markers ("401"/"403"/"400") are only
# used by :func:`is_token_rejection_error` (mirrors v2 authenticate()).
_TOKEN_REJECTION_MARKERS = (
    "dh-901",
    "dh-906",
    "invalid_authentication",
    "invalid token",
    "invalid_token",
    "unauthorized",
    "udapi100050",
    "authentication failed",
)


def _has_token_rejection_marker(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _TOKEN_REJECTION_MARKERS)


def is_token_rejection_response(status: int, body: object) -> bool:
    """Classify provider token rejection before domain normalization."""
    if status in {401, 403}:
        return True
    return status == 400 and _has_token_rejection_marker(str(body))


def is_token_rejection_error(exc: Exception) -> bool:
    """True when an adapter exception signals the broker rejected the token (G5).

    Mirrors v2 ``authenticate()`` classification: auth-status messages (401,
    403, and a funds 400) and business rejection codes (DH-901/DH-906, Invalid
    Token, Invalid_Authentication, UDAPI100050, Unauthorized). Non-token errors
    (404/5xx, Cloudflare 1010 WAF blocks, circuit-open, 429 rate limits) return
    False so callers re-raise WITHOUT minting.

    Status matching uses the ``failed with HTTP {status}`` phrase from
    :func:`require_success` (not bare digits) so an unrelated numeric substring
    (e.g. an instrument key ``40012``) cannot false-positive.
    """
    lowered = str(exc).lower()
    if any(phrase in lowered for phrase in ("http 401", "http 403", "http 400")):
        return True
    return _has_token_rejection_marker(lowered)


def verify_auth_connection(
    *,
    token_manager: TokenLifecyclePort | None,
    current_token: str,
    probe: Callable[[], object],
) -> bool:
    """Auth-verification probe (G5): refresh once on token rejection.

    Runs ``probe()`` (the funds read). On a token-rejection signal it mints a
    new durable generation exactly once via ``ensure_token(rejected_token=...)``
    and retries the probe once. Non-token failures re-raise untouched; a refresh
    failure (e.g. TOTP cooldown) propagates chained to the original rejection.
    Returns True only when the probe succeeds (first try or after refresh).
    The generation gate applies: when the rejected token is stale (a transport
    401-heal already replaced it), the refresh reuses the newer durable token
    instead of minting — exactly one new generation per probe at most.
    """
    try:
        probe()
        return True
    except Exception as exc:  # noqa: BLE001 — classification is by message/type
        if token_manager is None or not is_token_rejection_error(exc):
            raise
        # The broker rejected the durable token (401/403/DH-906/Invalid Token...).
        # ``current_token`` may be empty only when the caller supplied none (the
        # brokers always pre-materialize, so a plain mint here is defensive).
        try:
            if current_token:
                token_manager.ensure_token(rejected_token=current_token)
            else:
                token_manager.ensure_token()
            probe()
            return True
        except Exception as refresh_exc:  # noqa: BLE001 — surface the refresh failure
            raise refresh_exc from exc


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
    if _has_token_rejection_marker(str(body)):
        # Business rejection codes (DH-901/DH-906, Invalid Token, ...) mean the
        # durable token is invalid — surface as an auth failure (wins over order
        # classification) so callers refresh and retry instead of treating a
        # token problem as a permanent order rejection (G5).
        raise AuthenticationError(message)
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
    "is_token_rejection_error",
    "is_token_rejection_response",
    "parse_date",
    "parse_timestamp",
    "provider_key",
    "require_success",
    "resolve_instrument",
    "unwrap_data",
    "verify_auth_connection",
]
