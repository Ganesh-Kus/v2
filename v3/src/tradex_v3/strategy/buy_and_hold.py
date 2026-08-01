"""BuyAndHold — example strategy: buys once on the first bar close (F11, D-23)."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

from tradex_v3.domain.enums import OrderSide, OrderType
from tradex_v3.domain.execution import OrderRequest
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.market import Candle
from tradex_v3.domain.value_objects import Quantity


class BuyAndHold:
    """Buys once at the first bar's close with a LIMIT order."""

    strategy_id = "buy_and_hold"

    def __init__(
        self,
        order_callback: Callable[[OrderRequest], None],
        instrument: Instrument,
        quantity: int | Decimal,
    ) -> None:
        self._order_callback = order_callback
        self._instrument = instrument
        self._quantity = Decimal(quantity)
        self._bought = False

    def on_start(self, event: object | None = None) -> None:
        return None

    def on_stop(self, event: object | None = None) -> None:
        return None

    def on_quote(self, quote: object) -> None:
        return None

    def on_fill(self, fill: object) -> None:
        return None

    def on_event(self, event: object) -> None:
        return None

    def on_bar(self, candle: Candle, features: dict[str, float] | None = None) -> None:
        if self._bought:
            return
        self._bought = True
        self._order_callback(
            OrderRequest(
                instrument=self._instrument,
                side=OrderSide.BUY,
                order_type=OrderType.LIMIT,
                quantity=Quantity(value=self._quantity),
                price=candle.ohlc.close,
            )
        )


__all__ = ["BuyAndHold"]
