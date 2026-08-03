"""Contract tests for v3 injectable Dhan/Upstox HTTP API clients.

The clients are exercised through ProviderHttpClient with an in-memory fetch
fake. No network, credentials, or legacy imports are allowed.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.dhan_client import DhanApiClient
from tradex_v3.brokers.upstox import UpstoxBroker
from tradex_v3.brokers.upstox_client import UpstoxApiClient
from tradex_v3.domain import (
    AccountSnapshot,
    Equity,
    Expiry,
    HistoricalSeries,
    OptionChain,
    OrderId,
    OrderRequest,
    OrderSide,
    OrderType,
    Price,
    Quantity,
    TimeInForce,
)
from tradex_v3.domain.errors import CapabilityNotSupportedError
from tradex_v3.domain.value_objects import CorrelationId, InstrumentId
from tradex_v3.infra.provider_client import ProviderHttpClient


def _request(
    instrument: Equity,
    *,
    price: Price | None = None,
    missing_price: bool = False,
    target_price: Price | None = None,
    stop_loss_price: Price | None = None,
    trailing_jump: Price | None = None,
) -> OrderRequest:
    if price is None and not missing_price:
        price = Price(value=Decimal("100"))
    return OrderRequest(
        instrument=instrument,
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("2")),
        price=price,
        time_in_force=TimeInForce.DAY,
        correlation_id=CorrelationId(value="corr-1"),
        target_price=target_price,
        stop_loss_price=stop_loss_price,
        trailing_jump=trailing_jump,
    )


def _http(
    responses: list[tuple[int, object]],
) -> tuple[ProviderHttpClient, list[tuple[str, str, dict[str, Any]]]]:
    calls: list[tuple[str, str, dict[str, Any]]] = []
    queue = iter(responses)

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        return next(queue)

    return ProviderHttpClient(fetch=fetch), calls


def test_dhan_client_maps_order_payload_and_ack() -> None:
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "2885"})
    http, calls = _http([(200, {"orderId": "dhan-order-1"})])
    client = DhanApiClient(http=http, registry=registry, client_id="client-1")

    order_id = client.submit_order(_request(instrument))

    assert order_id == OrderId(value="dhan-order-1")
    method, path, kwargs = calls[0]
    assert (method, path) == ("POST", "/orders")
    assert kwargs["json"] == {
        "dhanClientId": "client-1",
        "exchangeSegment": "NSE_EQ",
        "securityId": "2885",
        "transactionType": "BUY",
        "quantity": 2,
        "orderType": "LIMIT",
        "productType": "INTRADAY",
        "validity": "DAY",
        "correlationId": "corr-1",
        "price": 100.0,
    }


def test_dhan_client_normalizes_quote_ltp_and_history() -> None:
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "2885"})
    start = datetime(2026, 8, 1, 9, 15, tzinfo=UTC)
    end = datetime(2026, 8, 1, 10, 15, tzinfo=UTC)
    http, calls = _http(
        [
            (
                200,
                {
                    "data": {
                        "NSE_EQ": {
                            "2885": {
                                "last_price": 101.25,
                                "volume": 500,
                                "ohlc": {"open": 100, "high": 102, "low": 99, "close": 100.5},
                                "depth": {
                                    "buy": [{"price": 101, "quantity": 10}],
                                    "sell": [{"price": 101.5, "quantity": 11}],
                                },
                            }
                        }
                    }
                },
            ),
            (200, {"data": {"NSE_EQ": {"2885": {"ltp": 101.25}}}}),
            (
                200,
                {
                    "open": [100, 101],
                    "high": [102, 103],
                    "low": [99, 100],
                    "close": [101, 102],
                    "volume": [50, 60],
                    "timestamp": [1785575700, 1785576000],
                },
            ),
        ]
    )
    client = DhanApiClient(http=http, registry=registry, client_id="client-1")

    quote = client.get_quote(instrument)
    ltp = client.ltp(instrument)
    history = client.history(instrument, "1m", start, end)

    assert quote.ltp == Price(value=Decimal("101.25"))
    assert quote.bid == Price(value=Decimal("101"))
    assert quote.ask == Price(value=Decimal("101.5"))
    assert ltp == Price(value=Decimal("101.25"))
    assert isinstance(history, HistoricalSeries)
    assert len(history.candles) == 2
    assert calls[0][1] == "/marketfeed/quote"
    assert calls[1][1] == "/marketfeed/ltp"
    assert calls[2][1] == "/charts/intraday"


def test_upstox_client_maps_order_payload_and_quote() -> None:
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    http, calls = _http(
        [
            (200, {"data": {"order_id": "up-order-1"}}),
            (
                200,
                {
                    "data": {
                        "NSE_EQ|INE002A01018": {
                            "last_price": 201.5,
                            "volume": 700,
                            "depth": {
                                "buy": [{"price": 201, "quantity": 20}],
                                "sell": [{"price": 202, "quantity": 25}],
                            },
                        }
                    }
                },
            ),
        ]
    )
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    order_id = client.submit_order(_request(instrument))
    quote = client.get_quote(instrument)

    assert order_id == OrderId(value="up-order-1")
    assert quote.ltp == Price(value=Decimal("201.5"))
    assert quote.bid == Price(value=Decimal("201"))
    assert quote.ask == Price(value=Decimal("202"))
    method, path, kwargs = calls[0]
    assert (method, path) == ("POST", "https://api-hft.upstox.com/v3/order/place")
    assert kwargs["json"] == {
        "instrument_token": "NSE_EQ|INE002A01018",
        "transaction_type": "BUY",
        "quantity": 2,
        "order_type": "LIMIT",
        "product": "I",
        "validity": "DAY",
        "disclosed_quantity": 0,
        "market_protection": -1,
        "tag": "corr-1",
        "price": 100.0,
    }
    assert calls[1][1] == "https://api.upstox.com/v2/market-quote/quotes"


def test_dhan_client_maps_option_chain_and_extensions() -> None:
    instrument = Equity.of("NSE", "NIFTY")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "13"})
    responses: list[tuple[int, object]] = [
        (200, {"data": {"expiryList": ["2026-08-27"]}}),
        (
            200,
            {
                "data": {
                    "last_price": 25000,
                    "oc": {
                        "25000": {
                            "ce": {"security_id": "ce-key", "last_price": 100},
                            "pe": {"security_id": "pe-key", "last_price": 90},
                        }
                    },
                }
            },
        ),
        (200, {"orderId": "super-1"}),
        (200, {"orderId": "forever-1"}),
        (200, {"orderIds": ["slice-1"]}),
        (200, {"authorizationId": "edis-1"}),
    ]
    http, calls = _http(responses)
    client = DhanApiClient(http=http, registry=registry, client_id="client-1")

    chain = client.get_option_chain(instrument)
    request = _request(
        instrument,
        target_price=Price(value=Decimal("110")),
        stop_loss_price=Price(value=Decimal("95")),
        trailing_jump=Price(value=Decimal("2")),
    )
    super_id = client.submit_super_order(request)
    forever_id = client.submit_forever_order(request)
    slice_ids = client.submit_slice_order(request, 1, None)
    edis_id = client.submit_edis(request)

    assert isinstance(chain, OptionChain)
    expiry = chain.expiry(date(2026, 8, 27))
    assert isinstance(expiry, Expiry)
    assert expiry.reference_price == Price(value=Decimal("25000"))
    assert expiry.atm().strike == Price(value=Decimal("25000"))
    assert super_id == OrderId(value="super-1")
    assert forever_id == OrderId(value="forever-1")
    assert slice_ids == [OrderId(value="slice-1")]
    assert edis_id == OrderId(value="edis-1")
    assert (
        registry.provider_key(InstrumentId.option("NFO", "NIFTY", date(2026, 8, 27), 25000, "CE"))
        == "ce-key"
    )
    assert (
        registry.provider_key(InstrumentId.option("NFO", "NIFTY", date(2026, 8, 27), 25000, "PE"))
        == "pe-key"
    )
    assert calls[0][1] == "/optionchain/expirylist"
    assert calls[1][1] == "/optionchain"
    assert calls[2][1] == "/super/orders"
    assert calls[3][1] == "/forever/orders"
    assert calls[4][1] == "/orders/slicing"
    assert calls[5][1] == "/edis/authorize"
    assert calls[2][2]["json"]["securityId"] == "13"
    assert calls[2][2]["json"]["targetPrice"] == 110.0
    assert calls[2][2]["json"]["stopLossPrice"] == 95.0
    assert calls[2][2]["json"]["trailingJump"] == 2.0


def test_dhan_super_order_rejects_incomplete_native_request() -> None:
    instrument = Equity.of("NSE", "NIFTY")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "13"})
    http, calls = _http([])
    client = DhanApiClient(http=http, registry=registry, client_id="client-1")

    with pytest.raises(ValueError, match="price, target_price, and stop_loss_price"):
        client.submit_super_order(_request(instrument))
    with pytest.raises(ValueError, match="price, target_price, and stop_loss_price"):
        client.submit_super_order(
            _request(
                instrument,
                missing_price=True,
                target_price=Price(value=Decimal("110")),
                stop_loss_price=Price(value=Decimal("95")),
            )
        )
    with pytest.raises(ValueError, match="protective prices are invalid"):
        client.submit_super_order(
            _request(
                instrument,
                target_price=Price(value=Decimal("90")),
                stop_loss_price=Price(value=Decimal("95")),
            )
        )
    assert calls == []


def test_upstox_client_maps_option_chain_forever_and_slice() -> None:
    instrument = Equity.of("NSE", "NIFTY")
    expiry = date(2026, 8, 27)
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_INDEX|Nifty 50"})
    from tradex_v3.domain.value_objects import InstrumentId

    for right, key in (("CE", "NFO_OPT|CE"), ("PE", "NFO_OPT|PE")):
        registry.register(
            InstrumentId.option("NFO", "NIFTY", expiry, 25000, right),
            {"key": key},
        )
    http, calls = _http(
        [
            (
                200,
                {
                    "data": {
                        "expiry": "2026-08-27",
                        "underlying_spot_price": 25000,
                        "chain": [
                            {
                                "strike_price": 25000,
                                "call_options": {
                                    "instrument_key": "NFO_CE|25000",
                                    "market_data": {"ltp": 100, "oi": 10},
                                },
                                "put_options": {
                                    "instrument_key": "NFO_PE|25000",
                                    "market_data": {"ltp": 90, "oi": 11},
                                },
                            }
                        ],
                    }
                },
            ),
            (200, {"data": {"order_id": "gtt-1"}}),
            (200, {"data": {"order_id": "slice-a"}}),
            (200, {"data": {"order_id": "slice-b"}}),
        ]
    )
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    chain = client.get_option_chain(instrument, expiry)
    forever_id = client.submit_forever_order(_request(instrument))
    slice_ids = client.submit_slice_order(_request(instrument), 2, None)

    assert isinstance(chain, OptionChain)
    assert chain.expiry(expiry) is not None
    assert chain.expiry(expiry).atm().strike == Price(value=Decimal("25000"))
    assert forever_id == OrderId(value="gtt-1")
    assert slice_ids == [OrderId(value="slice-a"), OrderId(value="slice-b")]
    assert (
        registry.provider_key(InstrumentId.option("NFO", "NIFTY", expiry, 25000, "CE"))
        == "NFO_CE|25000"
    )
    assert (
        registry.provider_key(InstrumentId.option("NFO", "NIFTY", expiry, 25000, "PE"))
        == "NFO_PE|25000"
    )
    assert calls[0][1] == "https://api.upstox.com/v2/option/chain"
    assert calls[0][2]["params"] == {
        "instrument_key": "NSE_INDEX|Nifty 50",
        "expiry_date": "2026-08-27",
    }
    assert calls[1][1] == "https://api-hft.upstox.com/v3/order/gtt/place"
    assert calls[2][1] == "https://api-hft.upstox.com/v3/order/place"
    assert calls[3][1] == "https://api-hft.upstox.com/v3/order/place"


def test_upstox_client_normalizes_history_and_account() -> None:
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    start = datetime(2026, 8, 1, tzinfo=UTC)
    end = datetime(2026, 8, 2, tzinfo=UTC)
    http, calls = _http(
        [
            (
                200,
                {"data": {"candles": [["2026-08-01T09:15:00+05:30", 100, 102, 99, 101, 500, 0]]}},
            ),
            (200, {"data": {"equity": {"available_margin": 50000}}}),
        ]
    )
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    history = client.history(instrument, "1d", start, end)
    account = client.get_account()

    assert isinstance(history, HistoricalSeries)
    assert history.candles[0].ohlc.close == Price(value=Decimal("101"))
    assert isinstance(account, AccountSnapshot)
    assert account.balance is not None
    assert account.balance.amount == Decimal("50000")
    assert calls[0][1].startswith("https://api.upstox.com/v2/historical-candle/")
    assert calls[1][1] == "https://api.upstox.com/v3/user/get-funds-and-margin"


def test_upstox_client_quote_falls_back_to_symbol_keyed_row() -> None:
    """LIVE Upstox keys market-quote by symbol form (``NSE_EQ:RELIANCE``); the
    adapter must still resolve the row when the registered key is the ISIN form
    (``NSE_EQ|INE002A01018``) and exactly one instrument is returned."""
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    http, calls = _http(
        [
            (
                200,
                {
                    "data": {
                        "NSE_EQ:RELIANCE": {
                            "last_price": 201.5,
                            "volume": 700,
                            "depth": {
                                "buy": [{"price": 201, "quantity": 20}],
                                "sell": [{"price": 202, "quantity": 25}],
                            },
                        }
                    }
                },
            )
        ]
    )
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    quote = client.get_quote(instrument)

    assert quote.ltp == Price(value=Decimal("201.5"))
    assert quote.bid == Price(value=Decimal("201"))
    assert quote.ask == Price(value=Decimal("202"))
    assert quote.volume == 700
    assert calls[0][1] == "https://api.upstox.com/v2/market-quote/quotes"


def test_upstox_client_ltp_and_depth_fall_back_to_symbol_keyed_row() -> None:
    """LTP and depth resolve the sole row when Upstox keys it by symbol form."""
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    http, calls = _http(
        [
            (
                200,
                {
                    "data": {
                        "NSE_EQ:RELIANCE": {
                            "last_price": 201.5,
                        }
                    }
                },
            ),
            (
                200,
                {
                    "data": {
                        "NSE_EQ:RELIANCE": {
                            "last_price": 201.5,
                            "depth": {
                                "buy": [{"price": 201, "quantity": 20}],
                                "sell": [{"price": 202, "quantity": 25}],
                            },
                        }
                    }
                },
            ),
        ]
    )
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    price = client.ltp(instrument)
    depth = client.depth(instrument)

    assert price == Price(value=Decimal("201.5"))
    assert depth.bids[0][0] == Price(value=Decimal("201"))
    assert depth.asks[0][0] == Price(value=Decimal("202"))


def test_upstox_client_quote_keeps_isin_keyed_row_preferred() -> None:
    """When the response already uses the registered ISIN key the adapter keeps
    the exact-key row and does not let the single-entry fallback hijack it."""
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    http, calls = _http(
        [
            (
                200,
                {
                    "data": {
                        "NSE_EQ|INE002A01018": {
                            "last_price": 301.5,
                            "depth": {
                                "buy": [{"price": 301, "quantity": 20}],
                                "sell": [{"price": 302, "quantity": 25}],
                            },
                        }
                    }
                },
            )
        ]
    )
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    quote = client.get_quote(instrument)

    assert quote.ltp == Price(value=Decimal("301.5"))
    assert quote.bid == Price(value=Decimal("301"))


def test_upstox_client_account_reads_live_available_to_trade() -> None:
    """LIVE ``/user/get-funds-and-margin`` returns ``available_to_trade`` with
    ``total``/``cash_available_to_trade``; the adapter must surface that as the
    account balance instead of reading the legacy ``equity.available_margin``."""
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    http, calls = _http(
        [
            (
                200,
                {
                    "data": {
                        "available_to_trade": {
                            "total": 75000,
                            "cash_available_to_trade": 70000,
                        },
                        "unavailable_to_trade": {"cash": 5000},
                    }
                },
            )
        ]
    )
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    account = client.get_account()

    assert isinstance(account, AccountSnapshot)
    assert account.balance is not None
    assert account.balance.amount == Decimal("75000")
    assert calls[0][1] == "https://api.upstox.com/v3/user/get-funds-and-margin"


def test_upstox_client_account_keeps_legacy_equity_margin() -> None:
    """Sandbox/legacy funds payloads (``equity.available_margin``) keep working."""
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    http, calls = _http([(200, {"data": {"equity": {"available_margin": 50000}}})])
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    account = client.get_account()

    assert account.balance is not None
    assert account.balance.amount == Decimal("50000")


def test_upstox_facade_rejects_missing_expiry_before_connection() -> None:
    broker = UpstoxBroker()

    with pytest.raises(CapabilityNotSupportedError):
        broker.get_option_chain(Equity.of("NSE", "NIFTY"))


def test_upstox_option_chain_discards_rows_for_other_expiries() -> None:
    instrument = Equity.of("NSE", "NIFTY")
    requested = date(2026, 8, 27)
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "NSE_INDEX|Nifty 50"})
    http, calls = _http(
        [
            (
                200,
                {
                    "data": {
                        "expiry": requested.isoformat(),
                        "chain": [
                            {
                                "expiry": "2026-09-03",
                                "strike_price": 25000,
                                "call_options": {"instrument_key": "wrong-ce"},
                                "put_options": {"instrument_key": "wrong-pe"},
                            }
                        ],
                    }
                },
            )
        ]
    )
    client = UpstoxApiClient(http=http, registry=registry, access_token="token")

    chain = client.get_option_chain(instrument, requested)

    assert chain.expiry(requested) is None
    assert (
        registry.provider_key(InstrumentId.option("NFO", "NIFTY", requested, 25000, "CE")) is None
    )
    assert (
        registry.provider_key(InstrumentId.option("NFO", "NIFTY", requested, 25000, "PE")) is None
    )
    assert len(calls) == 1
