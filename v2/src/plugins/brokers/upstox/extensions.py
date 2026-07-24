"""Upstox-specific broker extensions for v2 gateway.

Concrete extensions registered on ``UpstoxGateway.extensions``:
- ``UpstoxDepth20Extension`` — depth via WebSocket ``mode="full"``
- ``UpstoxDepth30Extension`` — genuine 30-level L3 depth via WebSocket
  ``mode="full_d30"``, NSE-only. Ported from legacy's
  ``UpstoxDepth30Extension`` (``src/brokers/providers/upstox/extensions/
  depth.py``) — confirmed against the live API that Upstox's real second
  depth tier is 30-level via ``full_d30``, not a 200-level product.

Looked up via ``gateway.extension(UpstoxDepth20Extension)``. Shared behavior
lives in ``common.extensions.BaseDepthExtension``.
"""

from __future__ import annotations

from typing import ClassVar

from domain.enums import ExchangeId
from domain.value_objects import InstrumentId
from plugins.brokers.common.extensions import BaseDepthExtension

# Mirrors legacy's nse_eligible_segments() — Upstox's full_d30 (30-level L3)
# feed is documented NSE-only; MCX/BSE instruments don't support it.
_NSE_ELIGIBLE_FOR_DEPTH30 = frozenset({ExchangeId.NSE, ExchangeId.NFO, ExchangeId.IDX})


class UpstoxDepth20Extension(BaseDepthExtension):
    """Market depth via Upstox WebSocket feed (``mode="full"``)."""

    _level_name: ClassVar[str] = "depth_20"
    _broker_name: ClassVar[str] = "upstox"
    _levels: ClassVar[int] = 20


class UpstoxDepth30Extension(BaseDepthExtension):
    """30-level L3 market depth via Upstox WebSocket feed (``mode="full_d30"``).

    NSE-only per Upstox's real API — see :meth:`is_available_for`.
    """

    _level_name: ClassVar[str] = "depth_30"
    _broker_name: ClassVar[str] = "upstox"
    _levels: ClassVar[int] = 30

    def is_available_for(self, instrument_id: InstrumentId) -> bool:
        """NSE-eligible segments only — mirrors legacy's real API restriction."""
        return instrument_id.exchange in _NSE_ELIGIBLE_FOR_DEPTH30
