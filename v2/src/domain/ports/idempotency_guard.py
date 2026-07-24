"""IdempotencyGuard protocol — deduplicate commands by correlation_id.

Ensures that duplicate order commands with the same correlation_id are
detected and the previous result is returned instead of executing twice.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from domain.value_objects import CorrelationId


@runtime_checkable
class IdempotencyGuard(Protocol):
    """Protocol for idempotency checking."""

    def check_and_reserve(self, correlation_id: CorrelationId) -> Any | None:
        """Check if correlation_id was seen before.

        Returns:
            - None: first time seeing this correlation_id (reserved)
            - prior_result: duplicate detected, return the previous result
        """
        ...

    def record_result(self, correlation_id: CorrelationId, result: Any) -> None:
        """Record the result for a correlation_id after successful execution."""
        ...


# Backward-compatible alias
IdempotencyGuardPort = IdempotencyGuard

__all__ = ["IdempotencyGuard", "IdempotencyGuardPort"]