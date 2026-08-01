"""Strategy protocol (F11, D-23)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from tradex_v3.domain.market import Candle


@runtime_checkable
class Strategy(Protocol):
    """A strategy consumes market events and emits orders via an order callback."""

    strategy_id: str

    def on_start(self, event: object | None = None) -> None: ...
    def on_stop(self, event: object | None = None) -> None: ...
    def on_bar(self, candle: Candle, features: dict[str, float] | None = None) -> None: ...
    def on_quote(self, quote: object) -> None: ...
    def on_fill(self, fill: object) -> None: ...
    def on_event(self, event: object) -> None: ...


__all__ = ["Strategy"]
