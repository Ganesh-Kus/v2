"""P1: UpstoxInstrumentAdapter.list_futures — futures derived from the loaded
instrument master (no live REST endpoint for this in the real Upstox API)."""

from __future__ import annotations

from unittest.mock import MagicMock

from domain.value_objects import InstrumentId
from plugins.brokers.upstox.adapters.instruments import UpstoxInstrumentAdapter

_SAMPLE_ROWS = [
    {
        "instrument_key": "NSE_FO|NIFTY24JULFUT",
        "symbol": "NIFTY24JULFUT",
        "segment": "NSE_FO",
        "instrument_type": "FUT",
        "underlying_symbol": "NIFTY",
        "expiry": "2024-07-25",
        "lot_size": 50,
    },
    {
        "instrument_key": "NSE_FO|NIFTY24AUGFUT",
        "symbol": "NIFTY24AUGFUT",
        "segment": "NSE_FO",
        "instrument_type": "FUT",
        "underlying_symbol": "NIFTY",
        "expiry": "2024-08-29",
        "lot_size": 50,
    },
    {
        "instrument_key": "NSE_FO|BANKNIFTY24JULFUT",
        "symbol": "BANKNIFTY24JULFUT",
        "segment": "NSE_FO",
        "instrument_type": "FUT",
        "underlying_symbol": "BANKNIFTY",
        "expiry": "2024-07-25",
        "lot_size": 15,
    },
    {
        "instrument_key": "NSE_FO|NIFTY24JUL24000CE",
        "symbol": "NIFTY24JUL24000CE",
        "segment": "NSE_FO",
        "instrument_type": "CE",
        "underlying_symbol": "NIFTY",
        "expiry": "2024-07-25",
        "strike_price": 24000,
    },
    {
        "instrument_key": "NSE_EQ|INE002A01018",
        "symbol": "RELIANCE",
        "segment": "NSE_EQ",
    },
]


def _adapter() -> UpstoxInstrumentAdapter:
    return UpstoxInstrumentAdapter(transport=MagicMock())


def test_list_futures_matches_underlying() -> None:
    adapter = _adapter()
    adapter._rows_to_instruments(_SAMPLE_ROWS)
    futures = adapter.list_futures(InstrumentId.index("NSE", "NIFTY"))
    assert len(futures) == 2
    assert all(f.instrument_id.right == "FUT" for f in futures)
    assert all(f.instrument_id.underlying == "NIFTY" for f in futures)


def test_list_futures_excludes_options_and_equities() -> None:
    adapter = _adapter()
    adapter._rows_to_instruments(_SAMPLE_ROWS)
    futures = adapter.list_futures(InstrumentId.index("NSE", "NIFTY"))
    symbols = {f.symbol for f in futures}
    assert "NIFTY24JUL24000CE" not in symbols
    assert "RELIANCE" not in symbols


def test_list_futures_sorted_by_expiry() -> None:
    adapter = _adapter()
    adapter._rows_to_instruments(_SAMPLE_ROWS)
    futures = adapter.list_futures(InstrumentId.index("NSE", "NIFTY"))
    assert futures[0].expiry < futures[1].expiry
    assert futures[0].symbol == "NIFTY24JULFUT"


def test_list_futures_returns_empty_for_unknown_underlying() -> None:
    adapter = _adapter()
    adapter._rows_to_instruments(_SAMPLE_ROWS)
    futures = adapter.list_futures(InstrumentId.index("NSE", "FINNIFTY"))
    assert futures == []


def test_list_futures_does_not_cross_contaminate_underlyings() -> None:
    adapter = _adapter()
    adapter._rows_to_instruments(_SAMPLE_ROWS)
    banknifty_futures = adapter.list_futures(InstrumentId.index("NSE", "BANKNIFTY"))
    assert len(banknifty_futures) == 1
    assert banknifty_futures[0].symbol == "BANKNIFTY24JULFUT"
