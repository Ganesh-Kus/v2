"""Dhan-specific broker extensions for v2 gateway.

Concrete extensions registered on ``DhanGateway.extensions``:
- ``DhanDepth20Extension`` — 20-level depth via WebSocket
- ``DhanDepth200Extension`` — 200-level depth via WebSocket

These are plain objects looked up via ``gateway.extension(DhanDepth20Extension)``.
Shared behavior lives in ``common.extensions.BaseDepthExtension``.
"""

from __future__ import annotations

from typing import ClassVar

from plugins.brokers.common.extensions import BaseDepthExtension


class DhanDepth20Extension(BaseDepthExtension):
    """20-level market depth via Dhan WebSocket feed."""

    _level_name: ClassVar[str] = "depth_20"
    _broker_name: ClassVar[str] = "dhan"
    _levels: ClassVar[int] = 20


class DhanDepth200Extension(BaseDepthExtension):
    """200-level market depth via Dhan WebSocket feed."""

    _level_name: ClassVar[str] = "depth_200"
    _broker_name: ClassVar[str] = "dhan"
    _levels: ClassVar[int] = 200
