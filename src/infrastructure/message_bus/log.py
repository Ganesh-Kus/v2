"""Canonical message-log implementations — in-memory and SQLite-backed.

The SQLite log persists a versioned, tagged representation and reconstructs
registered dataclass messages on read.  Domain event and enum types are
registered eagerly; application/test message types are registered when first
appended, so replay never imports an arbitrary module named by stored data.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from types import UnionType
from typing import Any, get_args, get_origin, get_type_hints
from uuid import UUID

from domain.ports.message_log import MessageLog

_TYPE_REGISTRY: dict[str, type[Any]] = {}


def _type_key(cls: type[Any]) -> str:
    return f"{cls.__module__}:{cls.__qualname__}"


def _register_type(cls: type[Any]) -> str:
    key = _type_key(cls)
    _TYPE_REGISTRY[key] = cls
    return key


def _register_domain_types() -> None:
    """Register the closed set of domain events and value types."""
    from domain import enums, events, value_objects

    for module in (enums, events, value_objects):
        for value in vars(module).values():
            if isinstance(value, type) and value.__module__ == module.__name__:
                _register_type(value)


_register_domain_types()


def _resolve_type(type_key: str, *, module: str | None = None, name: str | None = None) -> type[Any]:
    """Resolve only types already present in the explicit in-process registry."""
    cls = _TYPE_REGISTRY.get(type_key)
    if cls is None and module and name:
        cls = _TYPE_REGISTRY.get(f"{module}:{name}")
    if cls is None:
        raise ValueError(f"unregistered message type: {type_key}")
    return cls


def _encode(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        cls = type(value)
        return {
            "__kind__": "dataclass",
            "type": _register_type(cls),
            "fields": {
                field.name: _encode(getattr(value, field.name))
                for field in dataclasses.fields(value)
            },
        }
    if isinstance(value, Enum):
        return {
            "__kind__": "enum",
            "type": _register_type(type(value)),
            "value": value.value,
        }
    if isinstance(value, UUID):
        return {"__kind__": "uuid", "value": str(value)}
    if isinstance(value, datetime):
        return {"__kind__": "datetime", "value": value.isoformat()}
    if isinstance(value, date):
        return {"__kind__": "date", "value": value.isoformat()}
    if isinstance(value, Decimal):
        return {"__kind__": "decimal", "value": str(value)}
    if isinstance(value, tuple):
        return {"__kind__": "tuple", "items": [_encode(item) for item in value]}
    if isinstance(value, list):
        return {"__kind__": "list", "items": [_encode(item) for item in value]}
    if isinstance(value, dict):
        return {
            "__kind__": "dict",
            "items": [[_encode(key), _encode(item)] for key, item in value.items()],
        }
    if dataclasses.is_dataclass(value):
        raise TypeError(f"cannot encode dataclass type {type(value).__name__}")
    if hasattr(value, "__dict__"):
        cls = type(value)
        return {
            "__kind__": "object",
            "type": _register_type(cls),
            "fields": {key: _encode(item) for key, item in vars(value).items()},
        }
    return value


def _decode(value: Any, expected: Any = Any) -> Any:
    if not isinstance(value, dict) or "__kind__" not in value:
        return _coerce_legacy(value, expected)

    kind = value["__kind__"]
    if kind == "uuid":
        return UUID(value["value"])
    if kind == "datetime":
        return datetime.fromisoformat(value["value"])
    if kind == "date":
        return date.fromisoformat(value["value"])
    if kind == "decimal":
        return Decimal(value["value"])
    if kind == "enum":
        cls = _resolve_type(value["type"])
        return cls(value["value"])
    if kind == "tuple":
        args = get_args(expected)
        item_type = args[0] if args else Any
        return tuple(_decode(item, item_type) for item in value["items"])
    if kind == "list":
        args = get_args(expected)
        item_type = args[0] if args else Any
        return [_decode(item, item_type) for item in value["items"]]
    if kind == "dict":
        args = get_args(expected)
        key_type, item_type = args if len(args) == 2 else (Any, Any)
        return {
            _decode(key, key_type): _decode(item, item_type)
            for key, item in value["items"]
        }
    if kind in {"dataclass", "object"}:
        cls = _resolve_type(value["type"])
        hints = get_type_hints(cls) if dataclasses.is_dataclass(cls) else {}
        fields = {
            key: _decode(item, hints.get(key, Any))
            for key, item in value["fields"].items()
        }
        return cls(**fields)
    raise ValueError(f"unknown serialized value kind: {kind}")


def _coerce_legacy(value: Any, expected: Any) -> Any:
    """Read the untagged payload emitted by the former SQLite implementation."""
    if value is None or expected in (Any, object):
        return value

    origin = get_origin(expected)
    args = get_args(expected)
    if origin in (UnionType,):
        for candidate in args:
            if candidate is type(None):
                continue
            try:
                return _coerce_legacy(value, candidate)
            except (TypeError, ValueError):
                continue
        return value
    if str(origin) == "typing.Union":
        for candidate in args:
            if candidate is not type(None):
                try:
                    return _coerce_legacy(value, candidate)
                except (TypeError, ValueError):
                    continue
        return value
    if origin is list:
        item_type = args[0] if args else Any
        return [_coerce_legacy(item, item_type) for item in value]
    if origin is tuple:
        item_type = args[0] if args else Any
        return tuple(_coerce_legacy(item, item_type) for item in value)
    if origin is dict:
        key_type, item_type = args if len(args) == 2 else (Any, Any)
        return {
            _coerce_legacy(key, key_type): _coerce_legacy(item, item_type)
            for key, item in value.items()
        }
    if isinstance(expected, type) and issubclass(expected, Enum):
        return expected(value)
    if expected is UUID:
        return UUID(value)
    if expected is datetime:
        return datetime.fromisoformat(value)
    if expected is date:
        return date.fromisoformat(value)
    if expected is Decimal:
        return Decimal(value)
    if isinstance(expected, type) and dataclasses.is_dataclass(expected) and isinstance(value, dict):
        hints = get_type_hints(expected)
        return expected(**{
            key: _coerce_legacy(item, hints.get(key, Any))
            for key, item in value.items()
        })
    return value


def _json_serializer(obj: Any) -> Any:
    """Compatibility serializer for unsupported primitive payloads."""
    return _encode(obj)


class InMemoryMessageLog:
    """In-memory message log implementation."""

    def __init__(self) -> None:
        self._messages: list[object] = []

    def append(self, message: object) -> None:
        self._messages.append(message)

    def read(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Iterator[object]:
        for msg in self._messages:
            if start is not None or end is not None:
                ts = getattr(msg, "timestamp", None)
                if ts is not None:
                    if start is not None and ts < start:
                        continue
                    if end is not None and ts > end:
                        continue
            yield msg

    def read_session(self, session_id: str) -> Iterator[object]:
        for msg in self._messages:
            if getattr(msg, "session_id", None) == session_id:
                yield msg

    def clear(self) -> None:
        self._messages.clear()

    def close(self) -> None:
        """Release resources (none held). Idempotent."""


class SQLiteMessageLog:
    """SQLite-backed append-only message log with typed replay."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with self._connect() as conn:
            if self._db_path != ":memory:":
                conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    session_id TEXT,
                    message_type TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_timestamp ON messages(timestamp)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id)"
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _serialize(self, message: object) -> str:
        cls = type(message)
        _register_type(cls)
        return json.dumps(
            {
                "version": 1,
                "type": _type_key(cls),
                "data": _encode(message),
            },
            default=_json_serializer,
        )

    def _deserialize(self, row: sqlite3.Row) -> object:
        envelope = json.loads(row["payload"])
        type_key = envelope.get("type", "")
        cls = _resolve_type(
            type_key,
            module=envelope.get("module"),
            name=envelope.get("type"),
        )
        data = envelope.get("data", {})

        if isinstance(data, dict) and data.get("__kind__") in {"dataclass", "object"}:
            return _decode(data, cls)

        # Compatibility with the old log.py envelope, whose data was a plain
        # field mapping and whose datetime fields were heuristically restored.
        hints = get_type_hints(cls) if dataclasses.is_dataclass(cls) else {}
        fields = {
            key: _coerce_legacy(value, hints.get(key, Any))
            for key, value in data.items()
        }
        return cls(**fields)

    def append(self, message: object) -> None:
        timestamp = getattr(message, "timestamp", datetime.now(UTC))
        ts_str = timestamp.isoformat() if isinstance(timestamp, datetime) else str(timestamp)
        session_id = getattr(message, "session_id", None)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (timestamp, session_id, message_type, payload) VALUES (?, ?, ?, ?)",
                (ts_str, session_id, type(message).__name__, self._serialize(message)),
            )

    def read(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Iterator[object]:
        query = "SELECT * FROM messages WHERE 1=1"
        params: list[str] = []
        if start is not None:
            query += " AND timestamp >= ?"
            params.append(start.isoformat())
        if end is not None:
            query += " AND timestamp <= ?"
            params.append(end.isoformat())
        query += " ORDER BY timestamp ASC, id ASC"
        with self._connect() as conn:
            for row in conn.execute(query, params):
                yield self._deserialize(row)

    def read_session(self, session_id: str) -> Iterator[object]:
        with self._connect() as conn:
            for row in conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY timestamp ASC, id ASC",
                (session_id,),
            ):
                yield self._deserialize(row)

    def clear(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages")

    def close(self) -> None:
        """No persistent connection is held; provided for MessageLog contract. Idempotent."""


# Verify protocol conformance.
_in_memory_log: MessageLog = InMemoryMessageLog()
_sqlite_log: MessageLog = SQLiteMessageLog(":memory:")
del _in_memory_log, _sqlite_log

__all__ = ["InMemoryMessageLog", "MessageLog", "SQLiteMessageLog"]
