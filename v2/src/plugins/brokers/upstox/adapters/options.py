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

    def get_expiries(self, instrument_id: InstrumentId) -> list[str]:
        """Return expiry dates for the options chain of *instrument_id*.

        Uses the instrument token to resolve the underlying and calls
        the Upstox options expiry endpoint.
        """
        token = self._wire.instrument_key(instrument_id)
        native = self._transport.get(f"/option/expiry?instrument_token={token}")
        data = native.get("data", native) if isinstance(native, dict) else native
        if isinstance(data, list):
            return [str(d) for d in data]
        if isinstance(data, dict):
            return [str(v) for v in data.get("expiryList", data.get("expiries", []))]
        return []

    def get_option_chain(
        self, instrument_id: InstrumentId, expiry: str
    ) -> dict[str, Any]:
        """Return the option chain for *instrument_id* at *expiry*."""
        token = self._wire.instrument_key(instrument_id)
        native = self._transport.get(
            f"/option/chain",
            params={"instrument_token": token, "expiry_date": expiry},
        )
        data = native.get("data", native) if isinstance(native, dict) else native
        strikes: list[dict[str, Any]] = []
        if isinstance(data, dict):
            for strike_str, legs in data.items():
                strike = Decimal(str(strike_str))
                ce = legs.get("CE", {}) if isinstance(legs, dict) else {}
                pe = legs.get("PE", {}) if isinstance(legs, dict) else {}
                strikes.append(
                    {
                        "strike": strike,
                        "call": {
                            "ltp": _dec(ce.get("last_price")),
                            "oi": int(ce.get("open_interest", ce.get("oi", 0)) or 0),
                            "volume": int(ce.get("volume", 0) or 0),
                        },
                        "put": {
                            "ltp": _dec(pe.get("last_price")),
                            "oi": int(pe.get("open_interest", pe.get("oi", 0)) or 0),
                            "volume": int(pe.get("volume", 0) or 0),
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
            "instrument_token": token,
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