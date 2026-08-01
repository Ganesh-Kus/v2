"""WS-O contract tests: end-to-end TradingSession smoke (F12/F13/F15/F18, D-1/D-17/D-21).

Boots the full runtime stack — PaperBroker + TradingSession + ExecutionEngine +
OMS (PositionManager/TradingCache) + analytics — in a single process and walks
the quote -> scanner -> strategy signal -> order -> fill -> position lifecycle
through the real wiring in ``runtime.boot``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.config.schema import AppConfig
from tradex_v3.domain import (
    OHLC,
    Candle,
    Condition,
    Equity,
    HistoricalSeries,
    OrderReceipt,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    Price,
    Quantity,
    ScannerDefinition,
    ScannerResult,
    Timeframe,
)
from tradex_v3.domain.errors import CapabilityNotSupportedError, SessionStateError
from tradex_v3.execution.engine import ExecutionEngine
from tradex_v3.runtime.startup import RuntimeContext, boot
from tradex_v3.sdk.session import SessionState, TradingSession
from tradex_v3.strategy.buy_and_hold import BuyAndHold
from tradex_v3.strategy.engine import StrategyEngine


def _config() -> AppConfig:
    return AppConfig(environment="PAPER")


def _reliance() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request(quantity: int = 10, price: Decimal = Decimal("2500")) -> OrderRequest:
    return OrderRequest(
        instrument=_reliance(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal(quantity)),
        price=Price(value=price),
    )


def _candle(close: Decimal = Decimal("2500")) -> Candle:
    return Candle(
        instrument=_reliance(),
        timeframe=Timeframe.D1,
        ohlc=OHLC(
            open=Price(value=close),
            high=Price(value=close + Decimal(10)),
            low=Price(value=close - Decimal(10)),
            close=Price(value=close),
        ),
        volume=Quantity(value=Decimal("1000")),
        timestamp=datetime(2026, 7, 31, 10, 30, tzinfo=UTC),
    )


def _series() -> HistoricalSeries:
    candles = [
        Candle(
            instrument=_reliance(),
            timeframe=Timeframe.D1,
            ohlc=OHLC(
                open=Price(value=Decimal(100 + i)),
                high=Price(value=Decimal(102 + i)),
                low=Price(value=Decimal(98 + i)),
                close=Price(value=Decimal(100 + i)),
            ),
            volume=Quantity(value=Decimal(1000)),
            timestamp=datetime(2026, 7, 27 + i, 10, 30, tzinfo=UTC),
        )
        for i in range(5)
    ]
    return HistoricalSeries(
        instrument=_reliance(),
        timeframe=Timeframe.D1,
        candles=candles,
        start=candles[0].timestamp,
        end=candles[-1].timestamp,
    )


# ---------------------------------------------------------------------------
# Boot: full stack in one process
# ---------------------------------------------------------------------------


def test_boot_returns_full_runtime_stack() -> None:
    broker = PaperBroker()
    ctx = boot(_config(), broker=broker)
    assert isinstance(ctx, RuntimeContext)
    assert isinstance(ctx.engine, ExecutionEngine)
    assert ctx.session.state is SessionState.READY
    assert ctx.broker is broker
    assert ctx.cache is not None
    ctx.session.close()


def test_boot_engine_and_broker_share_state() -> None:
    broker = PaperBroker()
    ctx = boot(_config(), broker=broker)
    receipt = ctx.engine.submit(_request())
    assert receipt.status is OrderStatus.FILLED
    assert len(broker.get_orderbook()) == 1
    ctx.session.close()


# ---------------------------------------------------------------------------
# Full lifecycle: quote -> scanner -> strategy signal -> order -> fill -> position
# ---------------------------------------------------------------------------


def test_quote_scanner_strategy_order_fill_position_lifecycle() -> None:
    broker = PaperBroker(starting_cash=Decimal("1000000"))
    broker.set_quote(_reliance(), ltp=Price(value=Decimal("2500")))
    ctx = boot(_config(), broker=broker)
    session = ctx.session

    # 1. quote
    quote = session.market().quote(_reliance())
    assert quote.ltp.value == 2500

    # 2. scanner (paper tape empty => close 0.0, condition >= 0 matches)
    definition = ScannerDefinition(
        universe=[_reliance()],
        conditions=[Condition(name="close", operator=">=", threshold=0)],
    )
    results = session.scanner().run(definition)
    assert len(results) == 1
    assert isinstance(results[0], ScannerResult)
    assert results[0].rank == 1
    assert results[0].matched_conditions == ["close"]

    # 3. strategy signal -> order -> fill
    receipts: list[OrderReceipt] = []

    def route(request: OrderRequest) -> None:
        receipts.append(ctx.engine.submit(request))

    strategy_engine = StrategyEngine(order_callback=route)
    strategy_engine.register(
        BuyAndHold(
            order_callback=strategy_engine.emit_order,
            instrument=_reliance(),
            quantity=10,
        )
    )
    strategy_engine.on_bar(_candle())

    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt.status is OrderStatus.FILLED

    # 4. fill + position through the OMS
    order = ctx.engine.get_order(receipt.order_id)
    assert order is not None
    assert order.status is OrderStatus.FILLED
    assert order.filled_quantity.value == 10
    position = ctx.cache.get_position(_reliance())
    assert position is not None
    assert position.quantity.value == 10
    assert position.avg_price.value == 2500

    # 5. position visible through the session portfolio service
    positions = session.portfolio().get_positions()
    assert len(positions) == 1
    assert positions[0].quantity.value == 10

    session.close()
    assert session.state is SessionState.STOPPED


# ---------------------------------------------------------------------------
# Analytics bound to the session
# ---------------------------------------------------------------------------


def test_analytics_service_via_session() -> None:
    ctx = boot(_config())
    series = _series()
    sma = ctx.session.analytics().indicator(series, "sma", period=2)
    assert isinstance(sma, HistoricalSeries)
    assert len(sma.candles) == 4  # 5 closes, sma period 2 -> 4 values
    report = ctx.session.analytics().report("max_drawdown", series)
    assert "max_drawdown" in report
    ctx.session.close()


# ---------------------------------------------------------------------------
# Lifecycle gating + capability-loud failures
# ---------------------------------------------------------------------------


def test_session_state_gating() -> None:
    session = TradingSession(PaperBroker())
    assert session.state is SessionState.NEW
    with pytest.raises(SessionStateError):
        session.market()
    session.start()
    assert session.state is SessionState.READY
    with pytest.raises(SessionStateError):
        session.start()  # cannot start twice
    session.close()
    assert session.state is SessionState.STOPPED
    session.close()  # idempotent


def test_option_chain_is_capability_loud_via_session() -> None:
    ctx = boot(_config())
    with pytest.raises(CapabilityNotSupportedError):
        ctx.session.market().option_chain(_reliance())
    ctx.session.close()
