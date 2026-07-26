"""Dhan options adapter — expiry list, option chain, expired options data."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from domain.value_objects import InstrumentId
from plugins.brokers.dhan.wire import DhanWire
from shared.errors import MappingError

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport

logger = logging.getLogger(__name__)

# Dhan rejects expiryCode=0; map logical "nearest" (0) to 1.
_EXPIRY_CODE_OFFSET = 1

# Rolling-option API requires NSE_FNO (not IDX_I) for index underlyings.
_EXPIRED_EXCHANGE_SEGMENT = "NSE_FNO"

# Expiry flag values accepted by Dhan's rolling-options endpoint.
_EXPIRY_FLAG_WEEK = "WEEK"
_EXPIRY_FLAG_MONTH = "MONTH"

# Default interval (minutes) for expired-options OHLCV candles.
_DEFAULT_INTERVAL = 1

# Default required-data fields when the caller does not specify.
_DEFAULT_REQUIRED_DATA = ["open", "high", "low", "close", "volume", "oi", "spot"]


class DhanOptionsAdapter:
    """Broker-specific options surface for Dhan."""

    def __init__(self, transport: BaseTransport, wire: DhanWire) -> None:
        self._transport = transport
        self._wire = wire

    # ── Public API ──────────────────────────────────────────────────

    def get_expiries(
        self,
        instrument_id: InstrumentId,
    ) -> list[str]:
        """Return expiry dates for the options chain of *instrument_id*.

        Uses the underlying spot instrument (not the derivative) to
        resolve the security_id and segment, then calls
        ``/optionchain/expirylist``.
        """
        underlying = instrument_id.underlying
        if not underlying:
            raise MappingError(
                f"cannot resolve expiries for {instrument_id!r}: "
                "no underlying symbol (needed for options chain)"
            )
        sec = self._wire.security_id(instrument_id)
        segment = self._wire.get_segment(instrument_id)
        native = self._transport.post(
            "/optionchain/expirylist",
            json={
                "UnderlyingScrip": int(sec),
                "UnderlyingSeg": segment,
            },
        )
        if isinstance(native, list):
            values = native
        else:
            data = native.get("data", {})
            if isinstance(data, dict):
                values = data.get("expiryList") or data.get("expiries") or []
            elif isinstance(data, list):
                values = data
            else:
                values = []
        result = [str(v) for v in values]
        logger.info(
            "dhan_expiries_fetched",
            extra={"underlying": underlying, "count": len(result)},
        )
        return result

    def get_option_chain(
        self,
        instrument_id: InstrumentId,
        expiry: str,
    ) -> dict[str, Any]:
        """Return the full option chain for *instrument_id* at *expiry*.

        *expiry* is an ISO date string (YYYY-MM-DD). The wire layer
        maps expiryCode=0 to 1 to satisfy Dhan's API constraint.
        """
        sec = self._wire.security_id(instrument_id)
        segment = self._wire.get_segment(instrument_id)
        native = self._transport.post(
            "/optionchain",
            json={
                "UnderlyingScrip": int(sec),
                "UnderlyingSeg": segment,
                "Expiry": expiry,
            },
        )
        data = native.get("data", native)
        if isinstance(data, dict):
            spot = Decimal(str(data.get("last_price", 0)))
            oc = data.get("oc", {})
        else:
            spot = Decimal("0")
            oc = {}

        strikes = []
        for strike_str, legs in sorted(oc.items(), key=lambda kv: float(kv[0])):
            strike = Decimal(str(strike_str))
            ce = legs.get("ce", {}) or {}
            pe = legs.get("pe", {}) or {}
            strikes.append(
                {
                    "strike": strike,
                    "call": {
                        "ltp": _dec(ce.get("last_price")),
                        "oi": int(ce.get("oi", 0) or 0),
                        "volume": int(ce.get("volume", 0) or 0),
                        "iv": _dec(ce.get("implied_volatility")),
                    },
                    "put": {
                        "ltp": _dec(pe.get("last_price")),
                        "oi": int(pe.get("oi", 0) or 0),
                        "volume": int(pe.get("volume", 0) or 0),
                        "iv": _dec(pe.get("implied_volatility")),
                    },
                }
            )

        logger.info(
            "dhan_option_chain_fetched",
            extra={
                "instrument_id": instrument_id.value,
                "expiry": expiry,
                "strikes": len(strikes),
            },
        )
        return {"underlying": underlying_for_log(instrument_id), "expiry": expiry, "spot": spot, "strikes": strikes}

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
        """Fetch expired/rolling options OHLCV data from Dhan.

        Parameters
        ----------
        instrument_id:
            Underlying spot instrument (e.g. NIFTY on NSE).
        expiry_flag:
            ``"WEEK"`` or ``"MONTH"``.
        expiry_code:
            Logical expiry sequence: 0=nearest, 1=next, 2=third, 3=fourth.
            The wire layer maps 0 → 1 because Dhan rejects expiryCode=0.
        strike:
            Strike relative to spot (e.g. ``"ATM"``, ``"ATM+1"``).
        option_type:
            ``"CALL"`` or ``"PUT"``.
        from_date / to_date:
            Date range in ``YYYY-MM-DD`` format.
        required_data:
            Fields to fetch; defaults to OHLCV + OI + spot.
        interval:
            Candle interval in minutes (1, 5, 15, 25, 60).
        """
        resolved_expiry_code = self._resolve_expiry_code(expiry_code)
        resolved_flag = self._resolve_expiry_flag(expiry_flag)
        resolved_option_type = self._resolve_option_type(option_type)
        resolved_required = required_data if required_data is not None else _DEFAULT_REQUIRED_DATA
        resolved_interval = interval if interval is not None else _DEFAULT_INTERVAL

        sec = self._wire.security_id(instrument_id)
        # Dhan rolling-options requires NSE_FNO for index underlyings (IDX_I rejected).
        native = self._transport.post(
            "/charts/rollingoption",
            json={
                "securityId": int(sec),
                "exchangeSegment": _EXPIRED_EXCHANGE_SEGMENT,
                "instrument": "OPTIDX",
                "expiryFlag": resolved_flag,
                "expiryCode": resolved_expiry_code,
                "strike": strike,
                "drvOptionType": resolved_option_type,
                "requiredData": resolved_required,
                "fromDate": from_date,
                "toDate": to_date,
                "interval": resolved_interval,
            },
        )
        data = native.get("data", {})
        inner = data.get("data", data) if isinstance(data, dict) else {}

        result: dict[str, Any] = {"status": "success", "ce": None, "pe": None}
        if isinstance(inner, dict):
            ce = inner.get("ce")
            pe = inner.get("pe")
            result["ce"] = ce if ce and isinstance(ce, dict) and ce.get("timestamp") else None
            result["pe"] = pe if pe and isinstance(pe, dict) and pe.get("timestamp") else None

        ce_count = len(result["ce"]["timestamp"]) if result["ce"] else 0
        pe_count = len(result["pe"]["timestamp"]) if result["pe"] else 0
        logger.info(
            "dhan_expired_options_fetched",
            extra={
                "instrument_id": instrument_id.value,
                "expiry_flag": resolved_flag,
                "option_type": resolved_option_type,
                "ce_count": ce_count,
                "pe_count": pe_count,
            },
        )
        return result

    # ── Internal helpers ────────────────────────────────────────────

    def _resolve_expiry_code(self, code: int) -> int:
        """Map logical expiry_code 0 → 1 because Dhan rejects 0."""
        return code if code != 0 else code + _EXPIRY_CODE_OFFSET

    def _resolve_expiry_flag(self, flag: str) -> str:
        """Validate and normalise expiry_flag to WEEK or MONTH."""
        upper = flag.upper().strip()
        if upper == _EXPIRY_FLAG_WEEK:
            return upper
        if upper == _EXPIRY_FLAG_MONTH:
            return upper
        raise ValueError(f"expiry_flag must be 'WEEK' or 'MONTH', got {flag!r}")

    def _resolve_option_type(self, opt_type: str) -> str:
        """Validate and normalise option_type to CALL or PUT."""
        upper = opt_type.upper().strip()
        if upper in ("CALL", "CE"):
            return "CALL"
        if upper in ("PUT", "PE"):
            return "PUT"
        raise ValueError(f"option_type must be 'CALL' or 'PUT', got {opt_type!r}")


def underlying_for_log(instrument_id: InstrumentId) -> str:
    return instrument_id.underlying or instrument_id.value


def _dec(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    return Decimal(str(value))