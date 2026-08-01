"""BacktestEngine — strategy over bars with a FakeClock + simulated fills (F17, D-24)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from tradex_v3.domain.enums import OrderSide, OrderStatus
from tradex_v3.domain.execution import OrderRequest
from tradex_v3.domain.market import Candle
from tradex_v3.execution.engine import ExecutionEngine
from tradex_v3.execution.fill_sources import SimulatedFillSource
from tradex_v3.execution.position_manager import PositionManager
from tradex_v3.execution.trading_cache import TradingCache


class FakeClock:
    """Deterministic clock — start at a fixed instant, advance per bar (D-24)."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime.now(UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta


@dataclass(frozen=True, slots=True)
class BacktestResult:
    bars_processed: int
    orders_placed: int
    fills: int
    final_cash: Decimal = Decimal("0")
    realized_pnl: Decimal = Decimal("0")
    metadata: dict[str, object] = field(default_factory=dict)


class BacktestEngine:
    """Iterates bars, feeds a strategy, routes emitted orders through the engine."""

    def __init__(self, clock: FakeClock | None = None) -> None:
        self._clock = clock or FakeClock()
        self._cache = TradingCache()
        self._position_manager = PositionManager(self._cache)
        self._engine = ExecutionEngine(
            fill_source=SimulatedFillSource(),
            position_manager=self._position_manager,
            position_cache=self._cache,
        )

    def submit(self, request: OrderRequest) -> object:
        """Route a strategy order through the backtest engine (fills + OMS).

        Wire a strategy's order callback to this method so its orders are
        counted and filled inside the backtest.
        """
        return self._engine.submit(request)

    def run(
        self,
        bars: list[Candle],
        strategy: object | None = None,
    ) -> BacktestResult:
        cash = Decimal("0")
        for candle in bars:
            self._clock.advance(timedelta(seconds=60))
            if strategy is not None:
                on_bar = getattr(strategy, "on_bar", None)
                if on_bar is not None:
                    on_bar(candle, features=None)
        orders = self._engine.all_orders()
        for order in orders:
            if order.status is OrderStatus.FILLED and order.price is not None:
                notional = order.price.value * order.filled_quantity.value
                if order.side is OrderSide.BUY:
                    cash -= notional
                else:
                    cash += notional
        realized = sum(
            (p.realized_pnl.amount for p in self._cache.all_positions()),
            Decimal("0"),
        )
        return BacktestResult(
            bars_processed=len(bars),
            orders_placed=len(orders),
            fills=len([o for o in orders if o.status is OrderStatus.FILLED]),
            final_cash=cash,
            realized_pnl=realized,
        )


__all__ = ["BacktestEngine", "BacktestResult", "FakeClock"]
