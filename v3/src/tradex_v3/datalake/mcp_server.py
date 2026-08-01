"""MCP server surface over the datalake (F16) — minimal tool registry.

Exposes ``query_bars`` / ``sync_status`` / ``list_tables`` / ``get_schema``.
Unknown tool names raise ``ValueError`` (never silently ignored).
"""

from __future__ import annotations

from typing import Any

from tradex_v3.datalake.catalog import DataCatalog


class DatalakeMcpServer:
    def __init__(self, catalog: DataCatalog) -> None:
        self._catalog = catalog

    def list_tools(self) -> list[dict[str, str]]:
        return [
            {
                "name": "query_bars",
                "description": "Query OHLCV bars for a symbol in a time window.",
            },
            {"name": "sync_status", "description": "Report whether bars exist for a symbol."},
            {"name": "list_tables", "description": "List symbols with stored bars."},
            {"name": "get_schema", "description": "Return the datalake bar schema."},
        ]

    def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if name == "query_bars":
            return self._catalog.query_bars(
                str(arguments["symbol"]),
                arguments.get("start"),
                arguments.get("end"),
            )
        if name == "sync_status":
            return {"has_bars": self._catalog.has_bars(str(arguments["symbol"]))}
        if name == "list_tables":
            return self._catalog.list_tables()
        if name == "get_schema":
            return self._catalog.get_schema()
        raise ValueError(f"unknown tool: {name}")


__all__ = ["DatalakeMcpServer"]
