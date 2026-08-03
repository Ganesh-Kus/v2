"""Session-level provider data contracts for Dhan and Upstox.

These tests exercise the same broker factory/client/session path used by live
runtime wiring, while keeping the suite deterministic and credential-free.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.brokers.upstox import UpstoxBroker
from tradex_v3.config.schema import AppConfig, BrokerConfig
from tradex_v3.domain import Equity, HistoricalSeries, Price, Quote, Timeframe
from tradex_v3.infra.rate_limit import limiter_for_provider
from tradex_v3.runtime.startup import boot

_INSTRUMENT = Equity.of("NSE", "RELIANCE")
_DHAN_KEY = "2885"
_UPSTOX_KEY = "NSE_EQ|INE002A01018"
_START = datetime(2026, 8, 1, tzinfo=UTC)
_END = datetime(2026, 8, 3, tzinfo=UTC)


def _boot_config(provider: str) -> AppConfig:
    return AppConfig(
        environment="LIVE",
        live_enabled=True,
        live_orders_enabled=False,
        broker=BrokerConfig(name=provider, environment="LIVE"),
    )


def test_dhan_session_reads_quote_ltp_history_account_and_positions() -> None:
    registry = InstrumentRegistry()
    registry.register(_INSTRUMENT.instrument_id, {"key": _DHAN_KEY})
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        del method, kwargs
        calls.append(url)
        if url.endswith("/marketfeed/quote"):
            return 200, {
                "data": {
                    "NSE_EQ": {
                        _DHAN_KEY: {
                            "last_price": 2500,
                            "volume": 10,
                            "depth": {"buy": [], "sell": []},
                        }
                    }
                }
            }
        if url.endswith("/marketfeed/ltp"):
            return 200, {"data": {"NSE_EQ": {_DHAN_KEY: {"last_price": 2501}}}}
        if url.endswith("/charts/historical"):
            return 200, {
                "data": {
                    "timestamp": [1722470400],
                    "open": [2490],
                    "high": [2510],
                    "low": [2480],
                    "close": [2500],
                    "volume": [100],
                }
            }
        if url.endswith("/fundlimit"):
            return 200, {"data": {"availabelBalance": 100000}}
        if url.endswith("/positions") or url.endswith("/holdings"):
            return 200, {"data": []}
        raise AssertionError(f"unexpected Dhan URL: {url}")

    broker = DhanBroker.from_fetch(
        fetch=fetch,
        registry=registry,
        client_id="client-1",
        access_token="static-token",
        rate_limiter=limiter_for_provider("paper"),
    )
    context = boot(_boot_config("dhan"), broker=broker)
    try:
        market = context.session.market()
        portfolio = context.session.portfolio()
        quote = market.quote(_INSTRUMENT)
        ltp = market.ltp(_INSTRUMENT)
        history = market.history(_INSTRUMENT, Timeframe.D1, _START, _END)
        account = portfolio.get_account()
        positions = portfolio.get_positions()

        assert isinstance(quote, Quote)
        assert quote.ltp == Price(value=Decimal("2500"))
        assert ltp == Price(value=Decimal("2501"))
        assert isinstance(history, HistoricalSeries)
        assert len(history.candles) == 1
        assert account.balance is not None
        assert account.balance.amount == Decimal("100000")
        assert positions == []
        assert any(url.endswith("/marketfeed/quote") for url in calls)
        assert any(url.endswith("/charts/historical") for url in calls)
    finally:
        context.close()


def test_upstox_session_reads_quote_ltp_history_account_and_positions() -> None:
    registry = InstrumentRegistry()
    registry.register(_INSTRUMENT.instrument_id, {"key": _UPSTOX_KEY})
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        del method, kwargs
        calls.append(url)
        if url.endswith("/market-quote/quotes"):
            return 200, {
                "data": {
                    _UPSTOX_KEY: {
                        "last_price": 2500,
                        "volume": 10,
                        "depth": {"buy": [], "sell": []},
                    }
                }
            }
        if url.endswith("/market-quote/ltp"):
            return 200, {"data": {_UPSTOX_KEY: {"last_price": 2501}}}
        if "/historical-candle/" in url:
            return 200, {
                "data": {
                    "candles": [["2026-08-01T00:00:00+00:00", 2490, 2510, 2480, 2500, 100]]
                }
            }
        if url.endswith("/user/get-funds-and-margin"):
            return 200, {"data": {"available_to_trade": {"total": 100000}}}
        if url.endswith("/portfolio/short-term-positions") or url.endswith(
            "/portfolio/long-term-holdings"
        ):
            return 200, {"data": []}
        raise AssertionError(f"unexpected Upstox URL: {url}")

    broker = UpstoxBroker.from_fetch(
        fetch=fetch,
        registry=registry,
        access_token="static-token",
        rate_limiter=limiter_for_provider("paper"),
    )
    context = boot(_boot_config("upstox"), broker=broker)
    try:
        market = context.session.market()
        portfolio = context.session.portfolio()
        quote = market.quote(_INSTRUMENT)
        ltp = market.ltp(_INSTRUMENT)
        history = market.history(_INSTRUMENT, Timeframe.D1, _START, _END)
        account = portfolio.get_account()
        positions = portfolio.get_positions()

        assert isinstance(quote, Quote)
        assert quote.ltp == Price(value=Decimal("2500"))
        assert ltp == Price(value=Decimal("2501"))
        assert isinstance(history, HistoricalSeries)
        assert len(history.candles) == 1
        assert account.balance is not None
        assert account.balance.amount == Decimal("100000")
        assert positions == []
        assert any(url.endswith("/market-quote/quotes") for url in calls)
        assert any("/historical-candle/" in url for url in calls)
    finally:
        context.close()
