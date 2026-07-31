"""Risk DTOs — RiskContext snapshot + RiskCheckResult (re-exported from domain)."""

from __future__ import annotations
from dataclasses import dataclass

from decimal import Decimal

from domain.entities import Position
from domain.events import RiskCheckResult
from domain.value_objects import InstrumentId


__all__ = ["RiskCheckResult", "RiskContext"]


@dataclass(frozen=True, slots=True)
class RiskContext:
    """Snapshot at check time — positions, PnL, rate, margin."""

    positions: dict[InstrumentId, Position]
    daily_pnl: Decimal
    order_count: int
    available_margin: Decimal
