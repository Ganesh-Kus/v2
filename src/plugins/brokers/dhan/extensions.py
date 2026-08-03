"""Dhan-specific broker extensions for v2 gateway.

Concrete extensions registered on ``DhanGateway.extensions``:
- ``DhanSuperOrderExtension`` — super/bracket orders (place/cancel/modify)
- ``DhanForeverOrderExtension`` — forever/OCO orders (place/modify/cancel/get)
- ``DhanDepth20Extension`` — 20-level depth via WebSocket
- ``DhanDepth200Extension`` — 200-level depth via WebSocket

These are plain objects looked up via ``gateway.extension(DhanSuperOrderExtension)``.
Shared behavior lives in ``common.extensions.BaseDepthExtension`` for depth
and ``common.extensions.BrokerExtensions`` for the registry seam.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from plugins.brokers.common.extensions import BaseDepthExtension
from plugins.brokers.dhan.constants import DHAN_DEPTH_20_LEVELS, DHAN_DEPTH_200_LEVELS

if TYPE_CHECKING:
    from domain.commands import PlaceOrderCommand
    from plugins.brokers.dhan.gateway import DhanGateway


class DhanSuperOrderExtension:
    """Dhan super (bracket) order extension.

    Registered on ``DhanGateway.extensions`` as
    ``gateway.extension(DhanSuperOrderExtension)``.  Provides typed
    access to the super-order surface: place, cancel, modify.
    """

    _broker_name: ClassVar[str] = "dhan"

    def __init__(self, gateway: DhanGateway) -> None:
        self._gateway = gateway

    def place(self, command: PlaceOrderCommand) -> object:
        return self._gateway.place_super_order(
            {
                "instrument_id": command.instrument_id,
                "transaction_type": command.side.name,
                "quantity": command.quantity.value,
                "price": float(command.price.value) if command.price else 0,
                "order_type": command.order_type.name,
                "product_type": command.product_type.name if command.product_type else "INTRADAY",
            }
        )

    def cancel(self, order_id: str, leg_name: str = "ENTRY") -> object:
        return self._gateway.cancel_super_order(order_id, leg_name)

    def modify(self, order_id: str, command: PlaceOrderCommand) -> object:
        return self._gateway.modify_super_order(
            order_id,
            {
                "instrument_id": command.instrument_id,
                "transaction_type": command.side.name,
                "quantity": command.quantity.value,
                "price": float(command.price.value) if command.price else 0,
                "target_price": float(command.trigger_price.value) if command.trigger_price else 0,
                # NOTE: trigger_price is used for both target and stop-loss
                # because PlaceOrderCommand only exposes a single trigger_price.
                # A separate target_price field would be needed for true bracket semantics.
                "stop_loss_price": float(command.trigger_price.value)
                if command.trigger_price
                else 0,
            },
        )


class DhanForeverOrderExtension:
    """Dhan forever (OCO) order extension.

    Registered on ``DhanGateway.extensions`` as
    ``gateway.extension(DhanForeverOrderExtension)``.  Provides typed
    access to the forever-order surface: place, modify, cancel, list.
    """

    _broker_name: ClassVar[str] = "dhan"

    def __init__(self, gateway: DhanGateway) -> None:
        self._gateway = gateway

    def place(self, body: dict) -> object:
        return self._gateway.place_forever(body)

    def modify(self, order_id: str, body: dict) -> object:
        return self._gateway.modify_forever(order_id, body)

    def cancel(self, order_id: str) -> object:
        return self._gateway.cancel_forever(order_id)

    def list_orders(self) -> list:
        return self._gateway.get_forever()


class DhanCommonExtensions:
    """Common Dhan capabilities that don't fit a single extension type.

    Registered as a catch-all on ``DhanGateway.extensions`` for features
    like kill-switch, fund limits, margin calculator, and profile lookup.
    """

    _broker_name: ClassVar[str] = "dhan"

    def __init__(self, gateway: DhanGateway) -> None:
        self._gateway = gateway

    def kill_switch(self, enable: bool = True) -> dict:
        return self._gateway.kill_switch(enable)

    def status_kill_switch(self) -> dict:
        return self._gateway.status_kill_switch()

    def fund_limits(self) -> dict:
        return self._gateway.fund_limits()

    def margin_calculator(self, body: dict) -> dict:
        return self._gateway.margin_calculator(body)


class DhanDepth20Extension(BaseDepthExtension):
    """20-level market depth via Dhan WebSocket feed."""

    _level_name: ClassVar[str] = "depth_20"
    _broker_name: ClassVar[str] = "dhan"
    _levels: ClassVar[int] = DHAN_DEPTH_20_LEVELS


class DhanDepth200Extension(BaseDepthExtension):
    """200-level market depth via Dhan WebSocket feed."""

    _level_name: ClassVar[str] = "depth_200"
    _broker_name: ClassVar[str] = "dhan"
    _levels: ClassVar[int] = DHAN_DEPTH_200_LEVELS
