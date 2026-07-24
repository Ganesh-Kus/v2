"""SQLite-backed append-only MessageLog for replay and audit."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator

from domain.events import Message
from domain.value_objects import Timestamp


@dataclass(frozen=True, slots=True)
class LoggedMessage:
    """Persisted message record."""
    id: int
    timestamp: Timestamp
    event_type: str
    payload_json: str
    version: int


class MessageLog:
    """Append-only event store with range queries.

    Schema:
      messages(id INTEGER PRIMARY KEY, ts_ns INTEGER, event_type TEXT,
               payload_json TEXT, version INTEGER)
    Index on ts_ns for efficient time-range reads.
    """

    def __init__(self, db_path: Path | str) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_ns INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1
                )
            """)
            self._conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_messages_ts_ns ON messages(ts_ns)
            """)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Cursor]:
        """Transaction context."""
        cur = self._conn.cursor()
        try:
            yield cur
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def append(self, message: Message) -> None:
        """Persist a domain message."""
        ts = getattr(message, "timestamp", None)
        if ts is None:
            ts = datetime.now()
        ts_ns = int(ts.timestamp() * 1_000_000_000) if isinstance(ts, datetime) else int(ts)
        event_type = type(message).__name__
        payload = self._to_json(message)
        with self._tx() as cur:
            cur.execute(
                "INSERT INTO messages (ts_ns, event_type, payload_json, version) VALUES (?, ?, ?, ?)",
                (ts_ns, event_type, payload, 1),
            )

    def _to_json(self, message: Message) -> str:
        """Serialize message to JSON. Handles dataclasses, enums, UUIDs, Decimals."""
        from dataclasses import asdict, is_dataclass
        from decimal import Decimal
        from enum import Enum
        from uuid import UUID

        def default(o: object) -> object:
            if is_dataclass(o):
                return asdict(o)
            if isinstance(o, Enum):
                return o.value
            if isinstance(o, UUID):
                return str(o)
            if isinstance(o, Decimal):
                return str(o)
            if isinstance(o, datetime):
                return o.isoformat()
            if isinstance(o, Timestamp):
                return str(o.value)
            raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")

        return json.dumps(message, default=default)

    def read(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Iterator[Message]:
        """Read messages in timestamp range [start, end)."""
        start_ns = int(start.timestamp() * 1_000_000_000) if start else 0
        end_ns = int(end.timestamp() * 1_000_000_000) if end else 2**63 - 1

        cur = self._conn.execute(
            "SELECT ts_ns, event_type, payload_json, version FROM messages WHERE ts_ns >= ? AND ts_ns < ? ORDER BY ts_ns",
            (start_ns, end_ns),
        )
        for row in cur:
            ts_ns, event_type, payload_json, version = row
            # Note: Full deserialization would need event registry.
            # For replay, we yield raw JSON + type for consumers to reconstruct.
            yield _RawMessage(
                timestamp=Timestamp(ts_ns),
                event_type=event_type,
                payload_json=payload_json,
                version=version,
            )

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> MessageLog:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


@dataclass(frozen=True, slots=True)
class _RawMessage:
    """Minimal message for replay without full deserialization."""
    timestamp: Timestamp
    event_type: str
    payload_json: str
    version: int