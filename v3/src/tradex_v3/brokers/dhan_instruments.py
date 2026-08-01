"""Dhan instrument-master normalization (F19, D-27).

Rows are accepted as mappings so CSV readers and injected HTTP responses share
one deterministic path. Provider security IDs remain aliases; canonical domain
identity is built from exchange/contract metadata.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from tradex_v3.adapters.wire import InstrumentRegistry, normalize_exchange, normalize_symbol
from tradex_v3.domain.instruments import Equity, Future, Instrument, Option


def _value(row: Mapping[str, Any], *names: str) -> str:
    for name in names:
        value = row.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _parse_expiry(value: str) -> date:
    text = value.strip()
    if len(text) == 8 and text.isdigit():
        return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    if len(text) == 10 and text[4] == "-":
        return date.fromisoformat(text)
    parts = text.split("-")
    if len(parts) == 3 and len(parts[2]) == 4:
        return date(int(parts[2]), int(parts[1]), int(parts[0]))
    raise ValueError(f"invalid instrument expiry: {value!r}")


def load_dhan_rows(
    rows: Iterable[Mapping[str, Any]],
    registry: InstrumentRegistry,
) -> list[Instrument]:
    instruments: list[Instrument] = []
    for row in rows:
        exchange = normalize_exchange(_value(row, "SEM_EXM_EXCH_ID", "exchange"))
        segment = _value(row, "SEM_SEGMENT", "segment").upper()
        symbol = normalize_symbol(_value(row, "SEM_TRADING_SYMBOL", "trading_symbol", "symbol"))
        if not exchange or not symbol:
            continue
        expiry_text = _value(row, "SEM_EXPIRY_DATE", "expiry")
        option_type = _value(row, "SEM_OPTION_TYPE", "option_type", "right").upper()
        strike_text = _value(row, "SEM_STRIKE_PRICE", "strike")
        if option_type in {"CE", "PE"} and expiry_text and strike_text:
            instrument: Instrument = Option.of(
                "NFO" if exchange == "NSE" else exchange,
                symbol.replace("-EQ", ""),
                _parse_expiry(expiry_text),
                Decimal(strike_text),
                option_type,
            )
            asset_class = "OPTION"
        elif expiry_text and segment in {"D", "F", "FNO"}:
            instrument = Future.of(
                "NFO" if exchange == "NSE" else exchange,
                symbol.replace("-FUT", ""),
                _parse_expiry(expiry_text),
            )
            asset_class = "FUTURE"
        else:
            instrument = Equity.of(exchange, symbol)
            asset_class = "EQUITY"
        native_key = _value(row, "SEM_SMST_SECURITY_ID", "security_id", "securityId")
        meta: dict[str, object] = {"asset_class": asset_class, "raw": dict(row)}
        if native_key:
            meta["key"] = native_key
        registry.register(instrument.instrument_id, meta)
        if native_key:
            registry.add_alias(native_key, instrument.instrument_id)
        registry.add_alias(symbol, instrument.instrument_id)
        instruments.append(instrument)
    return instruments


__all__ = ["load_dhan_rows"]
