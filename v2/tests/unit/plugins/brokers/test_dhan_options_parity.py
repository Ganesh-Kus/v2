"""Unit checks for Dhan options + advanced-order wire surface."""

from __future__ import annotations

from domain.value_objects import InstrumentId
from plugins.brokers.dhan.adapters.options import DhanOptionsAdapter
from plugins.brokers.dhan.wire import DhanWire
from plugins.brokers.common.rate_limit import DHAN_RATE_LIMITS


class _FakeTransport:
    def __init__(self) -> None:
        self.last_path: str | None = None
        self.last_json: dict | None = None

    def post(self, path: str, **kwargs):
        self.last_path = path
        self.last_json = kwargs.get("json")
        if path == "/optionchain/expirylist":
            return {"data": {"expiryList": ["2026-07-30", "2026-08-06"]}}
        if path == "/optionchain":
            return {
                "data": {
                    "last_price": 25000,
                    "oc": {
                        "25000": {
                            "ce": {"last_price": 100, "oi": 10, "volume": 1, "implied_volatility": 0.1},
                            "pe": {"last_price": 90, "oi": 8, "volume": 2, "implied_volatility": 0.12},
                        }
                    },
                }
            }
        if path == "/charts/rollingoption":
            return {
                "data": {
                    "data": {
                        "ce": {"timestamp": [1, 2], "close": [1.0, 2.0]},
                        "pe": {"timestamp": [1], "close": [0.5]},
                    }
                }
            }
        return {"data": {}}

    def get(self, path: str, **kwargs):
        return {"data": []}

    def put(self, path: str, **kwargs):
        return {"data": {}}

    def delete(self, path: str, **kwargs):
        return {"status": "success"}


def test_expiry_code_zero_maps_to_one():
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.index("NSE", "NIFTY")
    wire.register_security(iid, "13", symbol="NIFTY", exchange="NSE", instrument_type="INDEX")
    transport = _FakeTransport()
    adapter = DhanOptionsAdapter(transport, wire)
    adapter.get_expired_options_data(
        iid,
        "WEEK",
        0,
        "ATM",
        "CALL",
        "2026-07-01",
        "2026-07-10",
    )
    assert transport.last_path == "/charts/rollingoption"
    assert transport.last_json is not None
    assert transport.last_json["expiryCode"] == 1
    assert transport.last_json["exchangeSegment"] == "NSE_FNO"


def test_get_expiries_and_option_chain():
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.index("NSE", "NIFTY")
    wire.register_security(iid, "13", symbol="NIFTY", exchange="NSE", instrument_type="INDEX")
    transport = _FakeTransport()
    adapter = DhanOptionsAdapter(transport, wire)
    expiries = adapter.get_expiries(iid)
    assert expiries == ["2026-07-30", "2026-08-06"]
    chain = adapter.get_option_chain(iid, "2026-07-30")
    assert chain["expiry"] == "2026-07-30"
    assert len(chain["strikes"]) == 1
    assert chain["strikes"][0]["strike"] == __import__("decimal").Decimal("25000")


def test_to_super_order_and_forever_builders():
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    super_body = wire.to_super_order(
        {
            "instrument_id": iid,
            "transaction_type": "BUY",
            "quantity": 1,
            "price": 100,
            "target_price": 110,
            "stop_loss_price": 95,
        }
    )
    assert super_body["dhanClientId"] == "C1"
    assert super_body["securityId"] == "2885"
    assert super_body["targetPrice"] == 110.0
    forever = wire.to_forever(
        {
            "instrument_id": iid,
            "order_flag": "SINGLE",
            "transaction_type": "BUY",
            "quantity": 1,
            "price": 100,
            "trigger_price": 99,
        }
    )
    assert forever["orderFlag"] == "SINGLE"
    assert forever["triggerPrice"] == 99.0


def test_dhan_quote_rate_limit_is_one_rps():
    assert float(DHAN_RATE_LIMITS["quotes"]["sustained_rps"]) == 1.0
