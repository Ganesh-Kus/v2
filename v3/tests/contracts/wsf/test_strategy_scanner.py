"""WS-F contract tests: ScannerEngine (F10) + StrategyEngine/BuyAndHold (F11)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from tradex_v3.domain import (
    OHLC,
    Candle,
    Condition,
    Equity,
    HistoricalSeries,
    OrderRequest,
    OrderSide,
    OrderType,
    Price,
    Quantity,
    ScannerDefinition,
    ScannerResult,
    Timeframe,
)
from tradex_v3.strategy.buy_and_hold import BuyAndHold
from tradex_v3.strategy.engine import StrategyEngine
from tradex_v3.strategy.protocols import Strategy
from tradex_v3.strategy.scanner import ScannerEngine


def _now() -> datetime:
    return datetime(2026, 7, 31, 10, 30, tzinfo=UTC)


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _series(closes: list[float]) -> HistoricalSeries:
    eq = _eq()
    candles = []
    for i, close in enumerate(closes, start=1):
        candles.append(
            Candle(
                instrument=eq,
                timeframe=Timeframe.D1,
                ohlc=OHLC(
                    open=Price(value=Decimal(str(close - 1))),
                    high=Price(value=Decimal(str(close + 1))),
                    low=Price(value=Decimal(str(close - 1))),
                    close=Price(value=Decimal(str(close))),
                ),
                volume=Quantity(value=Decimal("1000")),
                timestamp=_now() - timedelta(days=len(closes) - i),
            )
        )
    return HistoricalSeries(
        instrument=eq,
        timeframe=Timeframe.D1,
        candles=candles,
        start=candles[0].timestamp,
        end=candles[-1].timestamp,
    )


class _Market:
    """Stub market provider: returns a fixed series for any instrument."""

    def __init__(self, closes: list[float]) -> None:
        self._closes = closes

    def history(
        self,
        instrument: object,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        return _series(self._closes)


# ---------------------------------------------------------------------------
# F10 — ScannerEngine
# ---------------------------------------------------------------------------


def _definition(*conditions: Condition) -> ScannerDefinition:
    return ScannerDefinition(
        universe=[_eq(), Equity.of("NSE", "TCS")],
        conditions=list(conditions),
    )


def test_scanner_run_returns_scanner_results() -> None:
    engine = ScannerEngine(_Market([100.0, 101.0, 102.0, 103.0, 104.0]))
    results = engine.run(_definition())
    assert len(results) == 2
    assert all(isinstance(r, ScannerResult) for r in results)
    assert results[0].instrument in _definition().universe


def test_scanner_condition_matching_and_score() -> None:
    # close >= 103 matches RELIANCE's last close (104) but not TCS (104 too)...
    engine = ScannerEngine(_Market([100.0, 101.0, 102.0, 103.0, 104.0]))
    results = engine.run(_definition(Condition(name="close", operator=">=", threshold=103.0)))
    matched = [r for r in results if r.matched_conditions]
    assert len(matched) >= 1
    assert "close" in matched[0].matched_conditions
    assert matched[0].indicator_values["close"] == 104.0


def test_scanner_rank_and_top_limit() -> None:
    engine = ScannerEngine(_Market([100.0, 101.0, 102.0, 103.0, 104.0]))
    results = engine.run(_definition(Condition(name="close", operator=">=", threshold=0.0)))
    assert [r.rank for r in results] == [1, 2]  # 1-based, highest score first
    top = engine.top(_definition(Condition(name="close", operator=">=", threshold=0.0)), limit=1)
    assert len(top) == 1
    assert top[0].rank == 1


def test_scanner_empty_universe() -> None:
    engine = ScannerEngine(_Market([1.0, 2.0]))
    assert engine.run(ScannerDefinition(universe=[], conditions=[])) == []


# ---------------------------------------------------------------------------
# F11 — Strategy protocol, engine, BuyAndHold
# ---------------------------------------------------------------------------


class _RecordingStrategy:
    strategy_id = "rec"

    def __init__(self) -> None:
        self.bars: list[Candle] = []
        self.quotes: list[object] = []
        self.started = False
        self.stopped = False

    def on_start(self, event: object = None) -> None:
        self.started = True

    def on_stop(self, event: object = None) -> None:
        self.stopped = True

    def on_bar(self, candle: Candle, features: dict[str, float] | None = None) -> None:
        self.bars.append(candle)

    def on_quote(self, quote: object) -> None:
        self.quotes.append(quote)

    def on_fill(self, fill: object) -> None:
        return None

    def on_event(self, event: object) -> None:
        return None


def test_strategy_engine_routes_events() -> None:
    engine = StrategyEngine()
    strat = _RecordingStrategy()
    engine.register(strat)
    candle = _series([1.0, 2.0]).candles[0]
    engine.on_bar(candle, features={"close": 2.0})
    assert strat.bars == [candle]
    engine.on_quote(object())
    assert len(strat.quotes) == 1
    engine.start_strategy("rec")
    assert strat.started is True
    engine.unregister("rec")
    engine.on_bar(candle)
    assert len(strat.bars) == 1  # unregistered -> no fan-out


def test_strategy_engine_emit_order() -> None:
    placed: list[OrderRequest] = []
    engine = StrategyEngine(order_callback=placed.append)
    engine.emit_order(
        OrderRequest(
            instrument=_eq(),
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Quantity(value=Decimal("10")),
            price=Price(value=Decimal("100")),
        )
    )
    assert len(placed) == 1


def test_buy_and_hold_buys_once_on_first_bar() -> None:
    placed: list[OrderRequest] = []
    strategy: Strategy = BuyAndHold(
        order_callback=placed.append,
        instrument=_eq(),
        quantity=5,
    )
    candle = _series([100.0, 110.0]).candles[0]
    strategy.on_bar(candle)
    strategy.on_bar(candle)
    assert len(placed) == 1  # bought exactly once
    req = placed[0]
    assert req.side is OrderSide.BUY
    assert req.order_type is OrderType.LIMIT
    assert req.quantity.value == 5
    assert req.price.value == 100  # first bar close
