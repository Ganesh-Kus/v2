"""Domain port for audit sink."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class AuditSink(Protocol):
    """Port for audit logging."""

    def record(self, event: object) -> None: ...