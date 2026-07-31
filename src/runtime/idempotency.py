"""Runtime adapters for execution infrastructure contracts."""

from __future__ import annotations

from typing import Any

from application.execution.protocols import IdempotencyDuplicate
from domain.value_objects import CorrelationId
from infrastructure.idempotency import IdempotencyGuard, IdempotencyStatus


class EngineIdempotency:
    """Adapt the infrastructure guard to the execution-engine contract.

    New reservations return ``None``. Completed requests return an explicit
    wrapper, including completed ``None`` results. In-progress requests fail
    closed so they cannot submit a second order.
    """

    def __init__(self, guard: IdempotencyGuard) -> None:
        self._guard = guard

    def check_and_reserve(self, correlation_id: CorrelationId) -> Any:
        result = self._guard.check_and_reserve(correlation_id)
        if result.status is IdempotencyStatus.DUPLICATE:
            return IdempotencyDuplicate(result=result.prior_result)
        if result.status is IdempotencyStatus.PENDING:
            raise RuntimeError(
                f"correlation_id has a pending in-progress submission: {correlation_id.value}"
            )
        return None

    def record_result(self, correlation_id: CorrelationId, result: Any) -> None:
        self._guard.record_result(correlation_id, result)

    def release(self, correlation_id: CorrelationId) -> None:
        release = getattr(self._guard, "release", None)
        if release is not None:
            release(correlation_id)


__all__ = ["EngineIdempotency"]
