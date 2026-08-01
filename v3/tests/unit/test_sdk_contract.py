"""Unit smoke tests for the v3 SDK session (WS-B, capability-loud API)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from tradex_v3 import TradingSession
from tradex_v3.adapters.capabilities import BrokerCapabilities
from tradex_v3.domain import (
    OHLC,
    AccountId,
    AccountSnapshot,
    Candle,
    Depth,
    Equity,
    HistoricalSeries,
    Money,
    OrderId,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    PortfolioSnapshot,
    Position,
    Price,
    Quantity,
    Quote,
    Timeframe,
)


def _now() -> datetime:
    return datetime(2026, 7, 31, 10, 30, tzinfo=UTC)


def _request() -> OrderRequest:
    return OrderRequest(
        instrument=Equity.of("NSE", "RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Quantity(value=Decimal("10")),
    )


class _BrokerStub:
    def __init__(self) -> None:
        self.capabilities = BrokerCapabilities(
            supports_market_order=True,
            supports_limit_order=True,
            supports_cancel=True,
            supports_modify=True,
            supports_option_chain=True,
            supports_kill_switch=True,
        )
        self._eq = Equity.of("NSE", "RELIANCE")
        self._quote = Quote(
            instrument=self._eq,
            ltp=Price(value=Decimal("2490.50")),
            bid=Price(value=Decimal("2490.00")),
            ask=Price(value=Decimal("2491.00")),
            volume=100,
            timestamp=_now(),
            exchange="NSE",
            provider="stub",
        )

    def connect(self) -> None: ...

    def get_quote(self, instrument: object) -> Quote:
        return self._quote

    def ltp(self, instrument: object) -> Price:
        return Price(value=Decimal("2490.50"))

    def depth(self, instrument: object) -> Depth:
        return Depth(instrument=self._eq, timestamp=_now())

    def history(
        self,
        instrument: object,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        candle = Candle(
            instrument=self._eq,
            timeframe=timeframe,
            ohlc=OHLC(
                open=Price(value=Decimal("2480")),
                high=Price(value=Decimal("2500")),
                low=Price(value=Decimal("2470")),
                close=Price(value=Decimal("2490")),
            ),
            volume=Quantity(value=Decimal("1000")),
            timestamp=start,
        )
        return HistoricalSeries(
            instrument=self._eq,
            timeframe=timeframe,
            candles=[candle],
            start=start,
            end=end,
        )

    def submit_order(self, request: object) -> OrderId:
        return OrderId(value="ord-123")

    def get_positions(self) -> list[Position]:
        return [
            Position(
                instrument=self._eq,
                quantity=Quantity(value=Decimal("10")),
                avg_price=Price(value=Decimal("2480.00")),
                realized_pnl=Money(amount=Decimal("0"), currency="INR"),
                unrealized_pnl=Money(amount=Decimal("120.00"), currency="INR"),
            )
        ]

    def get_holdings(self) -> list[Position]:
        return self.get_positions()

    def get_account(self) -> AccountSnapshot:
        return AccountSnapshot(account_id=AccountId(value="ACC-1"))

    def get_portfolio(self) -> PortfolioSnapshot:
        return PortfolioSnapshot(positions=self.get_positions())


def _session() -> TradingSession:
    session = TradingSession(_BrokerStub())
    session.start()
    return session


def test_session_exposes_market_trade_and_portfolio_services() -> None:
    session = _session()
    assert session.market().__class__.__name__ == "MarketService"
    assert session.trade().__class__.__name__ == "TradeService"
    assert session.portfolio().__class__.__name__ == "PortfolioService"


def test_market_service_contract() -> None:
    session = _session()
    equity = Equity.of("NSE", "RELIANCE")
    quote = session.market().quote(equity)
    assert quote.instrument.underlying == "RELIANCE"
    assert session.market().ltp(equity) == Price(value=Decimal("2490.50"))
    assert session.market().depth(equity).instrument.underlying == "RELIANCE"


def test_trade_service_returns_receipt() -> None:
    session = _session()
    receipt = session.trade().place_order(_request())
    assert receipt.order_id == OrderId(value="ord-123")
    assert receipt.status == OrderStatus.SUBMITTED


def test_portfolio_service_contract() -> None:
    session = _session()
    positions = session.portfolio().get_positions()
    account = session.portfolio().get_account()
    assert len(positions) == 1
    assert account.account_id == AccountId(value="ACC-1")
    assert isinstance(account, AccountSnapshot)
    assert session.portfolio().get_portfolio().positions[0].instrument.underlying == "RELIANCE"


def test_history_returns_historical_series() -> None:
    session = _session()
    series = session.market().history(
        Equity.of("NSE", "RELIANCE"),
        Timeframe.M1,
        _now(),
        _now(),
    )
    assert isinstance(series, HistoricalSeries)
