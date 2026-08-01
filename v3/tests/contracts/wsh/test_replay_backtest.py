"""WS-H contract tests: ReplayEngine + BacktestEngine (F17)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from tradex_v3.domain import (
    OHLC,
    Candle,
    Equity,
    Price,
    Quantity,
    Timeframe,
)
from tradex_v3.infra.bus import EventBus
from tradex_v3.infra.message_log import InMemoryMessageLog
from tradex_v3.replay.backtest import BacktestEngine, BacktestResult, FakeClock
from tradex_v3.replay.engine import ReplayEngine


def _now() -> datetime:
    return datetime(2026, 7, 31, 10, 30, tzinfo=UTC)


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _candle(close: float, ts: datetime) -> Candle:
    return Candle(
        instrument=_eq(),
        timeframe=Timeframe.D1,
        ohlc=OHLC(
            open=Price(value=Decimal(str(close - 1))),
            high=Price(value=Decimal(str(close + 1))),
            low=Price(value=Decimal(str(close - 1))),
            close=Price(value=Decimal(str(close))),
        ),
        volume=Quantity(value=Decimal("1000")),
        timestamp=ts,
    )


# ---------------------------------------------------------------------------
# F17 — ReplayEngine: deterministic replay over the message log
# ---------------------------------------------------------------------------


def test_replay_engine_replays_messages_in_order() -> None:
    bus = EventBus()
    log = InMemoryMessageLog()
    for i in range(3):
        log.append({"seq": i})
    seen: list[object] = []
    bus.subscribe(dict, seen.append)
    engine = ReplayEngine(bus, log)
    count = engine.run()
    assert count == 3
    assert [m["seq"] for m in seen] == [0, 1, 2]


def test_replay_engine_is_deterministic() -> None:
    log = InMemoryMessageLog()
    for i in range(5):
        log.append({"seq": i})
    engine = ReplayEngine(EventBus(), log)
    assert engine.run() == 5
    assert engine.run() == 5  # same log + same range => same count every time


# ---------------------------------------------------------------------------
# F17 — BacktestEngine: FakeClock + strategy over bars with fills
# ---------------------------------------------------------------------------


def test_fake_clock_advances() -> None:
    clock = FakeClock(_now())
    clock.advance(timedelta(days=1))
    assert clock.now() == _now() + timedelta(days=1)


def test_backtest_engine_runs_and_reports_metrics() -> None:
    bars = [
        _candle(100.0, _now() - timedelta(days=2)),
        _candle(101.0, _now() - timedelta(days=1)),
        _candle(102.0, _now()),
    ]
    engine = BacktestEngine()
    result = engine.run(bars)
    assert isinstance(result, BacktestResult)
    assert result.bars_processed == 3
    assert result.final_cash == Decimal("0")  # no strategy -> no orders
    assert result.fills == 0


def test_backtest_engine_with_buy_strategy() -> None:
    from tradex_v3.strategy.buy_and_hold import BuyAndHold

    bars = [_candle(100.0, _now() - timedelta(days=1)), _candle(110.0, _now())]
    engine = BacktestEngine()
    strategy = BuyAndHold(order_callback=engine.submit, instrument=_eq(), quantity=10)
    result = engine.run(bars, strategy=strategy)
    assert result.bars_processed == 2
    assert result.orders_placed == 1
    assert result.fills == 1
    assert result.realized_pnl >= Decimal("0")
