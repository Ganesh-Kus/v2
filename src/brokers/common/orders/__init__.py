"""Common broker order adapters — shared base for Upstox, Dhan, and other providers.

Exports:
- BaseOrderCommandAdapter: shared idempotency + risk + transport orchestration
- BaseOrderGateway: shared safety guards + logging + correlation_id injection
"""
from __future__ import annotations

from brokers.common.orders.base_order_adapter import (
    BaseOrderCommandAdapter,
    BaseOrderGateway,
)

__all__ = [
    "BaseOrderCommandAdapter",
    "BaseOrderGateway",
]