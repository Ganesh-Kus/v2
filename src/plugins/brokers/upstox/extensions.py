"""Upstox-specific broker extensions for v2 gateway.

Concrete extensions registered on ``UpstoxGateway.extensions``:
- ``UpstoxForeverOrderExtension`` — GTT ("forever") orders (place/modify/cancel/get)
- ``UpstoxCommonExtensions`` — kill-switch, fund limits, margin calculator
- ``UpstoxDepth20Extension`` — 20-level depth via WebSocket
- ``UpstoxDepth30Extension`` — 30-level L3 depth via WebSocket (NSE-only)

Upstox has no super/bracket-order product (``supports_super_order=False`` in
real API capability snapshots) — no extension is registered for it.

Looked up via ``gateway.extension(UpstoxForeverOrderExtension)`` etc.
Shared behavior lives in ``common.extensions.BaseDepthExtension``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from domain.enums import ExchangeId
from domain.value_objects import InstrumentId
from plugins.brokers.common.extensions import BaseDepthExtension
from plugins.brokers.upstox.constants import UPSTOX_DEPTH_20_LEVELS, UPSTOX_DEPTH_30_LEVELS

if TYPE_CHECKING:
    from plugins.brokers.upstox.gateway import UpstoxGateway


# Mirrors legacy's nse_eligible_segments() — Upstox's full_d30 (30-level L3)
# feed is documented NSE-only; MCX/BSE instruments don't support it.
_NSE_ELIGIBLE_FOR_DEPTH30 = frozenset({ExchangeId.NSE, ExchangeId.NFO, ExchangeId.IDX})


class UpstoxForeverOrderExtension:
    """Upstox forever (OCO) order extension.

    Registered on ``UpstoxGateway.extensions`` as
    ``gateway.extension(UpstoxForeverOrderExtension)``.  Provides typed
    access to the forever-order surface: place, modify, cancel, list.
    """

    _broker_name: ClassVar[str] = "upstox"

    def __init__(self, gateway: UpstoxGateway) -> None:
        self._gateway = gateway

    def place(self, body: dict) -> object:
        return self._gateway.place_forever(body)

    def modify(self, order_id: str, body: dict) -> object:
        return self._gateway.modify_forever(order_id, body)

    def cancel(self, order_id: str) -> object:
        return self._gateway.cancel_forever(order_id)

    def list_orders(self) -> list:
        return self._gateway.get_forever()


class UpstoxCommonExtensions:
    """Common Upstox capabilities that don't fit a single extension type.

    Registered as a catch-all on ``UpstoxGateway.extensions`` for features
    like kill-switch, fund limits, margin calculator, and profile lookup.
    """

    _broker_name: ClassVar[str] = "upstox"

    def __init__(self, gateway: UpstoxGateway) -> None:
        self._gateway = gateway

    def kill_switch(self, enable: bool = True) -> dict:
        return self._gateway.kill_switch(enable)

    def status_kill_switch(self) -> dict:
        return self._gateway.status_kill_switch()

    def fund_limits(self) -> dict:
        return self._gateway.fund_limits()

    def margin_calculator(self, body: dict) -> dict:
        return self._gateway.margin_calculator(body)


class UpstoxDepth20Extension(BaseDepthExtension):
    """Market depth via Upstox WebSocket feed (``mode="full"``)."""

    _level_name: ClassVar[str] = "depth_20"
    _broker_name: ClassVar[str] = "upstox"
    _levels: ClassVar[int] = UPSTOX_DEPTH_20_LEVELS


class UpstoxDepth30Extension(BaseDepthExtension):
    """30-level L3 market depth via Upstox WebSocket feed (``mode="full_d30"``).

    NSE-only per Upstox's real API — see :meth:`is_available_for`.
    """

    _level_name: ClassVar[str] = "depth_30"
    _broker_name: ClassVar[str] = "upstox"
    _levels: ClassVar[int] = UPSTOX_DEPTH_30_LEVELS

    def is_available_for(self, instrument_id: InstrumentId) -> bool:
        """NSE-eligible segments only — mirrors legacy's real API restriction."""
        return instrument_id.exchange in _NSE_ELIGIBLE_FOR_DEPTH30
