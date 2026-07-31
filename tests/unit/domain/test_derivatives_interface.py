from datetime import date

import pytest

from domain.derivatives import ExpirySelection, OptionChainRequest
from domain.enums import ExchangeId
from domain.value_objects import InstrumentId


def test_derivative_display_symbols_are_trader_facing() -> None:
    expiry = date(2026, 7, 30)

    assert InstrumentId.future("NFO", "NIFTY", expiry).display_symbol == "NIFTY 30 JUL FUT"
    assert InstrumentId.option("NFO", "NIFTY", expiry, 25000, "CE").display_symbol == "NIFTY 30 JUL 25000 CE"


def test_derivative_requests_validate_boundaries() -> None:
    with pytest.raises(ValueError):
        ExpirySelection("NIFTY", ExchangeId.NFO, expiry_offset=-1)

    with pytest.raises(ValueError):
        OptionChainRequest("NIFTY", ExchangeId.NFO, date(2026, 7, 30), strike_count=0)
