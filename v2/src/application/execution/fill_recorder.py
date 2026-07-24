"""FillRecorder — decorator that records fills to MessageLog for replay."""

from __future__ import annotations

from application.execution.fill_sources import FillSource
from application.execution.protocols import FillSource as FillSourceProtocol
from domain.commands import PlaceOrderCommand
from domain.entities import Order
from domain.events import OrderFilled
from domain.value_objects import CorrelationId
from infrastructure.message_log import MessageLog


class FillRecorder(FillSourceProtocol):
    """Wrap a FillSource and record FILLED orders to MessageLog for later replay."""

    def __init__(self, inner: FillSource, message_log: MessageLog) -> None:
        self._inner = inner
        self._log = message_log

    def submit(self, command: PlaceOrderCommand) -> Order:
        order = self._inner.submit(command)
        if order.status.name == "FILLED":
            self._log.append(
                OrderFilled(
                    timestamp=command.timestamp if hasattr(command, "timestamp") else None,
                    correlation_id=command.correlation_id.value,
                    source=None,
                    order_id=order.order_id,
                    instrument_id=order.instrument_id,
                    side=order.side,
                    filled_qty=order.filled_quantity,
                    avg_price=order.price or order.filled_quantity,  # placeholder
                )
            )
        return order

    def cancel(self, order_id: str) -> None:
        self._inner.cancel(order_id)