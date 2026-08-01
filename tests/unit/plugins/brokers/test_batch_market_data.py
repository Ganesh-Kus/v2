"""P1: batch LTP/quote — adapter-level (native multi-key) + gateway delegation.

Dhan: POST /marketfeed/ltp|quote with a segment->[security_id] map (already
implemented at adapter level pre-P1; this adds gateway exposure + coverage).

Upstox: GET /v3/market-quote/ltp (comma-joined instrument_key, v3 host) and
GET /market-quote/quotes (v2 host), chunked at the real API's 500-key cap.
Rows are matched back to InstrumentId via each row's own instrument_token
field, not the response dict's outer (trading-symbol) key.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock

from domain.value_objects import InstrumentId, Price
from plugins.brokers.dhan.adapters.market_data import DhanMarketDataAdapter
from plugins.brokers.dhan.config import DhanConfig
from plugins.brokers.dhan.gateway import DhanGateway
from plugins.brokers.dhan.wire import DhanWire
from plugins.brokers.upstox.adapters.market_data import UpstoxMarketDataAdapter
from plugins.brokers.upstox.config import UpstoxConfig
from plugins.brokers.upstox.gateway import UpstoxGateway
from plugins.brokers.upstox.wire import UpstoxWire


class _FakeTransport:
    def __init__(self, responses: dict[str, Any]) -> None:
        self._responses = responses
        self.calls: list[tuple[str, str, dict]] = []

    def get(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("GET", path, kwargs))
        return self._responses.get(path, {})

    def post(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("POST", path, kwargs))
        return self._responses.get(path, {})

    def put(self, path: str, **kwargs: Any) -> Any:  # pragma: no cover - unused
        return {}

    def delete(self, path: str, **kwargs: Any) -> Any:  # pragma: no cover - unused
        return {}


# ---------------------------------------------------------------------------
# Dhan adapter-level batch (native segment-map batch — pre-existing, now covered)
# ---------------------------------------------------------------------------


def _dhan_wire_two() -> DhanWire:
    wire = DhanWire()
    wire.register_security(InstrumentId.parse("NSE:RELIANCE"), "2885")
    wire.register_security(InstrumentId.parse("NSE:TCS"), "11536")
    return wire


def test_dhan_get_batch_ltp() -> None:
    transport = _FakeTransport(
        {
            "/marketfeed/ltp": {
                "data": {"NSE_EQ": {"2885": {"last_price": 2500.5}, "11536": {"last_price": 3800.0}}}
            }
        }
    )
    adapter = DhanMarketDataAdapter(transport=transport, wire=_dhan_wire_two())
    result = adapter.get_batch_ltp(
        [InstrumentId.parse("NSE:RELIANCE"), InstrumentId.parse("NSE:TCS")]
    )
    assert result[InstrumentId.parse("NSE:RELIANCE")] == Price(value=Decimal("2500.5"))
    assert result[InstrumentId.parse("NSE:TCS")] == Price(value=Decimal("3800.0"))


def test_dhan_get_batch_quote() -> None:
    transport = _FakeTransport(
        {
            "/marketfeed/quote": {
                "data": {
                    "NSE_EQ": {
                        "2885": {"last_price": 2500.5, "ohlc": {}, "depth": {}},
                    }
                }
            }
        }
    )
    adapter = DhanMarketDataAdapter(transport=transport, wire=_dhan_wire_two())
    result = adapter.get_batch_quote([InstrumentId.parse("NSE:RELIANCE")])
    assert InstrumentId.parse("NSE:RELIANCE") in result


def test_dhan_gateway_ltp_batch_delegates() -> None:
    config = DhanConfig(allow_live_orders=True)
    gateway = DhanGateway(config=config)
    mock_conn = MagicMock()
    mock_conn.market_data.get_batch_ltp.return_value = {}
    gateway.connection = mock_conn
    result = gateway.ltp_batch([InstrumentId.parse("NSE:RELIANCE")])
    mock_conn.market_data.get_batch_ltp.assert_called_once()
    assert result == {}


def test_dhan_gateway_quote_batch_delegates() -> None:
    config = DhanConfig(allow_live_orders=True)
    gateway = DhanGateway(config=config)
    mock_conn = MagicMock()
    mock_conn.market_data.get_batch_quote.return_value = {}
    gateway.connection = mock_conn
    result = gateway.quote_batch([InstrumentId.parse("NSE:RELIANCE")])
    mock_conn.market_data.get_batch_quote.assert_called_once()
    assert result == {}


# ---------------------------------------------------------------------------
# Upstox adapter-level batch (new: v3 LTP host + v2 quotes, chunked at 500)
# ---------------------------------------------------------------------------

_V3 = "https://api.upstox.com/v3"


def _upstox_wire_two() -> UpstoxWire:
    wire = UpstoxWire()
    wire.register_key(InstrumentId.parse("NSE:RELIANCE"), "NSE_EQ|INE002A01018")
    wire.register_key(InstrumentId.parse("NSE:TCS"), "NSE_EQ|INE467B01029")
    return wire


def test_upstox_get_batch_ltp_uses_v3_host() -> None:
    transport = _FakeTransport(
        {
            f"{_V3}/market-quote/ltp": {
                "data": {
                    "NSE_EQ:RELIANCE": {
                        "instrument_token": "NSE_EQ|INE002A01018",
                        "last_price": 2500.5,
                    },
                    "NSE_EQ:TCS": {
                        "instrument_token": "NSE_EQ|INE467B01029",
                        "last_price": 3800.0,
                    },
                }
            }
        }
    )
    adapter = UpstoxMarketDataAdapter(transport, _upstox_wire_two(), config=UpstoxConfig())
    result = adapter.get_batch_ltp(
        [InstrumentId.parse("NSE:RELIANCE"), InstrumentId.parse("NSE:TCS")]
    )
    assert result[InstrumentId.parse("NSE:RELIANCE")] == Price(value=Decimal("2500.5"))
    assert result[InstrumentId.parse("NSE:TCS")] == Price(value=Decimal("3800.0"))
    get_calls = [c for c in transport.calls if c[0] == "GET"]
    assert get_calls[0][1] == f"{_V3}/market-quote/ltp"
    params = get_calls[0][2]["params"]
    assert set(params["instrument_key"].split(",")) == {
        "NSE_EQ|INE002A01018",
        "NSE_EQ|INE467B01029",
    }


def test_upstox_get_batch_quote_uses_v2_host() -> None:
    transport = _FakeTransport(
        {
            "/market-quote/quotes": {
                "data": {
                    "NSE_EQ:RELIANCE": {
                        "instrument_token": "NSE_EQ|INE002A01018",
                        "last_price": 2500.5,
                        "depth": {},
                    },
                }
            }
        }
    )
    adapter = UpstoxMarketDataAdapter(transport, _upstox_wire_two(), config=UpstoxConfig())
    result = adapter.get_batch_quote([InstrumentId.parse("NSE:RELIANCE")])
    assert InstrumentId.parse("NSE:RELIANCE") in result
    get_calls = [c for c in transport.calls if c[0] == "GET"]
    assert get_calls[0][1] == "/market-quote/quotes"


def test_upstox_batch_chunks_at_500_keys() -> None:
    wire = UpstoxWire()
    ids = []
    for i in range(600):
        iid = InstrumentId.equity("NSE", f"SYM{i}")
        wire.register_key(iid, f"NSE_EQ|KEY{i}")
        ids.append(iid)
    transport = _FakeTransport({f"{_V3}/market-quote/ltp": {"data": {}}})
    adapter = UpstoxMarketDataAdapter(transport, wire, config=UpstoxConfig())
    adapter.get_batch_ltp(ids)
    get_calls = [c for c in transport.calls if c[0] == "GET"]
    assert len(get_calls) == 2  # 600 keys / 500-per-request cap -> 2 chunks
    assert len(get_calls[0][2]["params"]["instrument_key"].split(",")) == 500
    assert len(get_calls[1][2]["params"]["instrument_key"].split(",")) == 100


def test_upstox_batch_skips_unresolvable_instruments() -> None:
    wire = UpstoxWire()
    wire.register_key(InstrumentId.parse("NSE:RELIANCE"), "NSE_EQ|INE002A01018")
    transport = _FakeTransport({f"{_V3}/market-quote/ltp": {"data": {}}})
    adapter = UpstoxMarketDataAdapter(transport, wire, config=UpstoxConfig())
    # TCS was never registered — must be skipped, not raise.
    result = adapter.get_batch_ltp(
        [InstrumentId.parse("NSE:RELIANCE"), InstrumentId.parse("NSE:TCS")]
    )
    assert result == {}


def test_upstox_gateway_ltp_batch_delegates() -> None:
    config = UpstoxConfig(allow_live_orders=True)
    gateway = UpstoxGateway(config=config)
    mock_conn = MagicMock()
    mock_conn.market_data.get_batch_ltp.return_value = {}
    gateway.connection = mock_conn
    result = gateway.ltp_batch([InstrumentId.parse("NSE:RELIANCE")])
    mock_conn.market_data.get_batch_ltp.assert_called_once()
    assert result == {}


def test_upstox_gateway_quote_batch_delegates() -> None:
    config = UpstoxConfig(allow_live_orders=True)
    gateway = UpstoxGateway(config=config)
    mock_conn = MagicMock()
    mock_conn.market_data.get_batch_quote.return_value = {}
    gateway.connection = mock_conn
    result = gateway.quote_batch([InstrumentId.parse("NSE:RELIANCE")])
    mock_conn.market_data.get_batch_quote.assert_called_once()
    assert result == {}
