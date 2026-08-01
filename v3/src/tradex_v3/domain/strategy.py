"""Strategy and scanner objects (FDS 05 §6.6/§6.8, decision D-12).

Baseline schemas committed here; evaluation-engine schemas are ratified at
Phase 7 (08-api-decisions.md P-5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from tradex_v3.domain.enums import OrderSide
from tradex_v3.domain.execution import Position
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.serialization import Serializable
from tradex_v3.domain.value_objects import Money


@dataclass(frozen=True, slots=True)
class Signal(Serializable):
    instrument: Instrument
    direction: OrderSide
    strength: float
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StrategyContext(Serializable):
    session: Any  # TradingSession; forward ref resolved at runtime (WS-B)
    position: Position | None = None
    balance: Money | None = None


@dataclass(frozen=True, slots=True)
class Condition(Serializable):
    """Scanner condition shape (D-12): no ``Any`` in public contracts."""

    name: str
    params: dict[str, Any] = field(default_factory=dict)
    operator: str = ">"
    threshold: float | int | None = None


@dataclass(frozen=True, slots=True)
class ScannerDefinition(Serializable):
    universe: list[Instrument] = field(default_factory=list)
    conditions: list[Condition] = field(default_factory=list)
    rank_by: str = "score"
    limit: int = 20


@dataclass(frozen=True, slots=True)
class ScannerResult(Serializable):
    instrument: Instrument
    score: float
    matched_conditions: list[str]
    indicator_values: dict[str, float]
    rank: int
    metadata: dict[str, Any] = field(default_factory=dict)


__all__ = ["Condition", "ScannerDefinition", "ScannerResult", "Signal", "StrategyContext"]
