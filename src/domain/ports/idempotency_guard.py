"""IdempotencyGuard protocol — deduplicate commands by correlation_id.

Ensures that duplicate order commands with the same correlation_id are
detected and the previous result is returned instead of executing twice.
In-progress reservations are reported explicitly, and failed attempts can
release their reservation so a later retry is allowed.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from domain.value_objects import CorrelationId


@runtime_checkable
class IdempotencyGuard(Protocol):
    """Protocol for idempotency checking."""

    def check_and_reserve(self, correlation_id: CorrelationId) -> Any:
        """Reserve a new ID or return an explicit duplicate decision.

        Implementations must distinguish a new reservation from an in-progress
        reservation and a completed request, including a completed ``None``
        result. Callers must never treat ``PENDING`` as a new request.
        """
        ...

    def record_result(self, correlation_id: CorrelationId, result: Any) -> None:
        """Record the result for a correlation_id after execution."""
        ...

    # Implementations may expose release(correlation_id) for failed-attempt
    # cleanup; callers must feature-detect it for compatibility.


# Backward-compatible alias
IdempotencyGuardPort = IdempotencyGuard

__all__ = ["IdempotencyGuard", "IdempotencyGuardPort"]