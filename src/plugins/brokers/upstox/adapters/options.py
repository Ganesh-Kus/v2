"""Upstox options adapter — expiry list, option chain, expired options data."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from domain.value_objects import InstrumentId
from plugins.brokers.upstox.wire import UpstoxWire
from shared.errors import MappingError

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport

logger = logging.getLogger(__name__)


class UpstoxOptionsAdapter:
    """Broker-specific options surface for Upstox."""

    def __init__(self, transport: BaseTransport, wire: UpstoxWire) -> None:
        self._transport = transport
        self._wire = wire

    # NOTE: expiry listing intentionally lives on UpstoxInstrumentAdapter
    # (list_expiries), not here — the real /v2/option/expiry REST endpoint
    # is deprecated (HTTP 400), so expiries are derived from the loaded
    # instrument master instead. See UpstoxGateway.expiry_list.

    def get_option_chain(
        self, instrument_id: InstrumentId, expiry: str
    ) -> dict[str, Any]:
        """Return the option chain for *instrument_id* at *expiry*.

        The real ``/v2/option/chain`` response is a *list* of per-strike
        objects (``strike_price``/``call_options``/``put_options``, each leg's
        ltp/oi/volume nested under ``market_data``) — confirmed live and
        matches legacy ``src/brokers/providers/upstox/mappers/options_mapper.py
        ::to_option_contract``. Not a dict keyed by strike with flat CE/PE
        legs (the shape this parser wrongly assumed before).
        """
        token = self._wire.instrument_key(instrument_id)
        native = self._transport.get(
            "/option/chain",
            params={"instrument_key": token, "expiry_date": expiry},
        )
        data = native.get("data", native) if isinstance(native, dict) else native
        strikes: list[dict[str, Any]] = []
        if isinstance(data, list):
            for entry in data:
                if not isinstance(entry, dict):
                    continue
                strike_raw = entry.get("strike_price")
                if strike_raw is None:
                    continue
                ce_md = _leg_market_data(entry.get("call_options"))
                pe_md = _leg_market_data(entry.get("put_options"))
                strikes.append(
                    {
                        "strike": Decimal(str(strike_raw)),
                        "call": {
                            "ltp": _dec(ce_md.get("ltp")),
                            "oi": int(ce_md.get("oi", 0) or 0),
                            "volume": int(ce_md.get("volume", 0) or 0),
                        },
                        "put": {
                            "ltp": _dec(pe_md.get("ltp")),
                            "oi": int(pe_md.get("oi", 0) or 0),
                            "volume": int(pe_md.get("volume", 0) or 0),
                        },
                    }
                )
        return {"underlying": instrument_id.underlying or instrument_id.value, "expiry": expiry, "strikes": strikes}

    def get_expired_options_data(
        self,
        instrument_id: InstrumentId,
        expiry_flag: str,
        expiry_code: int,
        strike: str,
        option_type: str,
        from_date: str,
        to_date: str,
        required_data: list[str] | None = None,
        interval: int | None = None,
    ) -> dict[str, Any]:
        """Fetch expired/rolling options OHLCV data from Upstox."""
        token = self._wire.instrument_key(instrument_id)
        params: dict[str, Any] = {
            "instrument_key": token,
            "expiry_flag": expiry_flag,
            "expiry_code": expiry_code,
            "strike": strike,
            "option_type": option_type.upper(),
            "from_date": from_date,
            "to_date": to_date,
        }
        if required_data:
            params["required_data"] = required_data
        if interval is not None:
            params["interval"] = interval
        native = self._transport.get("/charts/rollingoption", params=params)
        data = native.get("data", native) if isinstance(native, dict) else native
        return {"status": "success", "ce": data.get("CE") if isinstance(data, dict) else None, "pe": data.get("PE") if isinstance(data, dict) else None}


def _dec(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    return Decimal(str(value))


def _leg_market_data(leg: Any) -> dict[str, Any]:
    if not isinstance(leg, dict):
        return {}
    md = leg.get("market_data")
    return md if isinstance(md, dict) else {}