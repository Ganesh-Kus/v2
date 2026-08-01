"""Upstox instrument-key normalization (F20, D-28).

The loader accepts decoded JSON/CSV-like mappings and keeps provider-native
instrument keys as aliases around canonical v3 instrument objects.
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
    if len(text) == 10 and text[2] == "-":
        day, month, year = text.split("-")
        return date(int(year), int(month), int(day))
    raise ValueError(f"invalid instrument expiry: {value!r}")


def load_upstox_rows(
    rows: Iterable[Mapping[str, Any]],
    registry: InstrumentRegistry,
) -> list[Instrument]:
    instruments: list[Instrument] = []
    for row in rows:
        native_key = _value(row, "instrument_key", "instrumentKey", "key")
        exchange = normalize_exchange(_value(row, "exchange", "exchange_code"))
        segment = _value(row, "segment", "exchange_segment").upper()
        symbol = normalize_symbol(_value(row, "trading_symbol", "tradingSymbol", "symbol", "name"))
        kind = _value(row, "instrument_type", "instrumentType", "type").upper()
        expiry_text = _value(row, "expiry", "expiry_date", "expiryDate")
        right = _value(row, "option_type", "optionType", "right").upper()
        strike_text = _value(row, "strike_price", "strikePrice", "strike")
        if not exchange or not symbol:
            continue
        if kind in {"OPT", "OPTION"} or right in {"CE", "PE"}:
            if not (expiry_text and strike_text and right in {"CE", "PE"}):
                raise ValueError(f"incomplete Upstox option row: {dict(row)!r}")
            instrument: Instrument = Option.of(
                "NFO" if exchange == "NSE" else exchange,
                symbol,
                _parse_expiry(expiry_text),
                Decimal(strike_text),
                right,
            )
            asset_class = "OPTION"
        elif kind in {"FUT", "FUTURE"} or segment in {"NSE_FO", "BSE_FO"} and expiry_text:
            if not expiry_text:
                raise ValueError(f"incomplete Upstox future row: {dict(row)!r}")
            instrument = Future.of(
                "NFO" if exchange == "NSE" else exchange,
                symbol.replace(" FUT", ""),
                _parse_expiry(expiry_text),
            )
            asset_class = "FUTURE"
        else:
            instrument = Equity.of(exchange, symbol)
            asset_class = "EQUITY"
        meta: dict[str, object] = {"asset_class": asset_class, "raw": dict(row)}
        if native_key:
            meta["key"] = native_key
        registry.register(instrument.instrument_id, meta)
        if native_key:
            registry.add_alias(native_key, instrument.instrument_id)
        registry.add_alias(symbol, instrument.instrument_id)
        instruments.append(instrument)
    return instruments


__all__ = ["load_upstox_rows"]
