"""Durable SQLite execution stores (F12/F13, N8).

The stores are deliberately small and synchronous. SQLite transactions provide
restart survival and a process-safe reservation boundary without introducing an
external dependency.
"""

from __future__ import annotations

import importlib
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from tradex_v3.domain.execution import Order
from tradex_v3.domain.serialization import from_dict, to_dict
from tradex_v3.domain.value_objects import CorrelationId, OrderId
from tradex_v3.execution.engine import IdempotencyDuplicate, IdempotencyGuard, OrderStore


def _encode(value: Any) -> str:
    return json.dumps(to_dict(value), separators=(",", ":"))


def _decode(value: str) -> Any:
    payload = json.loads(value)
    if not isinstance(payload, dict):
        return payload
    marker = payload.get("__type__")
    if not isinstance(marker, str) or not marker.startswith("tradex_v3."):
        return payload
    module_name, _, qualname = marker.rpartition(".")
    try:
        obj: object = importlib.import_module(module_name)
        for part in qualname.split("."):
            obj = getattr(obj, part)
        if isinstance(obj, type):
            return from_dict(obj, payload)
    except (AttributeError, ImportError, ValueError):
        pass
    return payload


class SQLiteOrderStore(OrderStore):
    """SQLite-backed implementation of the canonical ``OrderStore`` protocol."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._path), timeout=30.0, check_same_thread=False)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS orders "
            "(order_id TEXT PRIMARY KEY, payload TEXT NOT NULL, row_order INTEGER)"
        )
        self._conn.commit()

    def upsert(self, order: Order) -> None:
        if self._conn is None:
            raise RuntimeError("SQLiteOrderStore is closed")
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO orders(order_id, payload, row_order) VALUES (?, ?, "
                "COALESCE((SELECT row_order FROM orders WHERE order_id = ?), "
                "(SELECT COALESCE(MAX(row_order), 0) + 1 FROM orders))) "
                "ON CONFLICT(order_id) DO UPDATE SET payload=excluded.payload",
                (order.order_id.value, _encode(order), order.order_id.value),
            )

    def get(self, order_id: OrderId) -> Order | None:
        if self._conn is None:
            raise RuntimeError("SQLiteOrderStore is closed")
        key = order_id.value if isinstance(order_id, OrderId) else str(order_id)
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM orders WHERE order_id = ?", (key,)
            ).fetchone()
        if row is None:
            return None
        restored = _decode(row[0])
        return restored if isinstance(restored, Order) else None

    def all_orders(self) -> list[Order]:
        if self._conn is None:
            raise RuntimeError("SQLiteOrderStore is closed")
        with self._lock:
            rows = self._conn.execute("SELECT payload FROM orders ORDER BY row_order").fetchall()
        return [order for row in rows if isinstance(order := _decode(row[0]), Order)]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


class SQLiteIdempotencyGuard(IdempotencyGuard):
    """Persistent correlation-id guard with transactional reservation."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._path), timeout=30.0, check_same_thread=False)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS idempotency "
            "(correlation_id TEXT PRIMARY KEY, state TEXT NOT NULL, result TEXT)"
        )
        self._conn.commit()

    def check_and_reserve(self, correlation_id: CorrelationId) -> IdempotencyDuplicate | None:
        if self._conn is None:
            raise RuntimeError("SQLiteIdempotencyGuard is closed")
        key = str(correlation_id.value)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT state, result FROM idempotency WHERE correlation_id = ?", (key,)
            ).fetchone()
            if row is not None and row[0] == "completed":
                self._conn.commit()
                return IdempotencyDuplicate(result=_decode(row[1]))
            if row is not None and row[0] == "reserved":
                self._conn.rollback()
                raise RuntimeError(f"idempotency key is already reserved: {key}")
            self._conn.execute(
                "INSERT INTO idempotency(correlation_id, state, result) "
                "VALUES (?, 'reserved', NULL)",
                (key,),
            )
            self._conn.commit()
        return None

    def record_result(self, correlation_id: CorrelationId, result: Any) -> None:
        if self._conn is None:
            raise RuntimeError("SQLiteIdempotencyGuard is closed")
        key = str(correlation_id.value)
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE idempotency SET state='completed', result=? WHERE correlation_id=?",
                (_encode(result), key),
            )

    def release(self, correlation_id: CorrelationId) -> None:
        if self._conn is None:
            raise RuntimeError("SQLiteIdempotencyGuard is closed")
        key = str(correlation_id.value)
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM idempotency WHERE correlation_id=?", (key,))

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


__all__ = ["SQLiteIdempotencyGuard", "SQLiteOrderStore"]
