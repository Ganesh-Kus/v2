"""RiskModel protocol — synchronous pre-trade risk checks.

The ExecutionEngine calls risk_model.check_order() before submitting to any
fill source. The protocol is intentionally minimal — rules are composed in the
implementation (application/risk/rules.py).
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from domain.commands import PlaceOrderCommand
from domain.events import RiskCheckResult


@runtime_checkable
class RiskModel(Protocol):
    """Protocol for pre-trade risk checks."""

    def check_order(
        self, command: PlaceOrderCommand, context: Any = None
    ) -> RiskCheckResult:
        """Evaluate a command against risk rules.

        Args:
            command: The order command to evaluate.
            context: RiskContext snapshot (positions, PnL, rate, margin).

        Returns:
            RiskCheckResult with approved=True/False and optional reason/limits.
        """
        ...


# Backward-compatible aliases for existing codebase references.
RiskManager = RiskModel
RiskManagerPort = RiskModel

__all__ = ["RiskModel", "RiskManager", "RiskManagerPort"]