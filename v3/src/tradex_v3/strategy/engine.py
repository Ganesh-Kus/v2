"""StrategyEngine — routes market events to registered strategies (F11, D-23)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from tradex_v3.strategy.protocols import Strategy


class StrategyEngine:
    def __init__(self, order_callback: Callable[[Any], None] | None = None) -> None:
        self._order_callback = order_callback
        self._strategies: dict[str, Strategy] = {}

    def register(self, strategy: Strategy) -> None:
        self._strategies[strategy.strategy_id] = strategy

    def unregister(self, strategy_id: str) -> None:
        self._strategies.pop(strategy_id, None)

    def on_bar(self, candle: Any, features: dict[str, float] | None = None) -> None:
        for strategy in self._strategies.values():
            strategy.on_bar(candle, features)

    def on_quote(self, quote: Any) -> None:
        for strategy in self._strategies.values():
            strategy.on_quote(quote)

    def on_fill(self, fill: Any) -> None:
        for strategy in self._strategies.values():
            strategy.on_fill(fill)

    def on_event(self, event: Any) -> None:
        for strategy in self._strategies.values():
            strategy.on_event(event)

    def emit_order(self, request: Any) -> None:
        if self._order_callback is not None:
            self._order_callback(request)

    def start_strategy(self, strategy_id: str) -> None:
        strategy = self._strategies.get(strategy_id)
        if strategy is not None:
            strategy.on_start(None)

    def stop_strategy(self, strategy_id: str) -> None:
        strategy = self._strategies.get(strategy_id)
        if strategy is not None:
            strategy.on_stop(None)


__all__ = ["StrategyEngine"]
