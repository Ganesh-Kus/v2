"""Datalake catalog (F16): durable, file-backed bar store.

One JSONL file per symbol under the catalog root. ``write_bars`` upserts by
timestamp; ``read_bars`` filters by an optional window; ``query_bars`` is the
JSON-safe variant used by the MCP server.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


def _safe_symbol(symbol: str) -> str:
    return symbol.strip().upper().replace(":", "_").replace("/", "_")


def _parse_ts(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class DataCatalog:
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, symbol: str) -> Path:
        return self._root / f"{_safe_symbol(symbol)}.jsonl"

    # -- writes -----------------------------------------------------------------

    def write_bars(self, symbol: str, bars: list[dict[str, Any]]) -> None:
        """Upsert bars by ISO timestamp; sorted, single-file rewrite."""
        index = {row["timestamp"]: row for row in self._read_all(symbol)}
        for bar in bars:
            index[bar["timestamp"]] = bar
        rows = sorted(index.values(), key=lambda row: row["timestamp"])
        with self._path(symbol).open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, sort_keys=True) + "\n")

    # -- reads ------------------------------------------------------------------

    def read_bars(
        self,
        symbol: str,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for row in self._read_all(symbol):
            ts = _parse_ts(row["timestamp"])
            if start is not None and ts < start:
                continue
            if end is not None and ts > end:
                continue
            row = dict(row)
            row["timestamp"] = ts
            out.append(row)
        return out

    def query_bars(
        self,
        symbol: str,
        start: str | datetime | None = None,
        end: str | datetime | None = None,
    ) -> list[dict[str, Any]]:
        """JSON-safe rows (ISO timestamps) for the MCP surface."""
        s = _parse_ts(start) if isinstance(start, str) else start
        e = _parse_ts(end) if isinstance(end, str) else end
        rows = self.read_bars(symbol, start=s, end=e)
        return [
            {
                **{k: v for k, v in row.items() if k != "timestamp"},
                "timestamp": row["timestamp"].isoformat(),
            }
            for row in rows
        ]

    def has_bars(self, symbol: str) -> bool:
        path = self._path(symbol)
        return path.exists() and path.stat().st_size > 0

    def list_tables(self) -> list[str]:
        return sorted(path.stem for path in self._root.glob("*.jsonl"))

    def get_schema(self) -> list[str]:
        return ["timestamp", "open", "high", "low", "close", "volume"]

    # -- internals ---------------------------------------------------------------

    def _read_all(self, symbol: str) -> list[dict[str, Any]]:
        path = self._path(symbol)
        if not path.exists():
            return []
        with path.open("r", encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]


__all__ = ["DataCatalog"]
