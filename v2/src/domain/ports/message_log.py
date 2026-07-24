"""MessageLog port — protocol for durable message logging and replay.

Infrastructure provides concrete implementations (in-memory, SQLite, etc.).
Application components depend on this protocol for event persistence.
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterator, Protocol, runtime_checkable


@runtime_checkable
class MessageLog(Protocol):
    """Protocol for message logging and replay."""

    def append(self, message: object) -> None:
        """Append a message to the log."""
        ...

    def read(
        self,
        start: datetime | None = None,
        end: datetime | None = None
    ) -> Iterator[object]:
        """Read messages within a timestamp range (inclusive)."""
        ...

    def read_session(self, session_id: str) -> Iterator[object]:
        """Read all messages for a specific session."""
        ...

    def clear(self) -> None:
        """Clear all messages from the log."""
        ...


__all__ = ["MessageLog"]