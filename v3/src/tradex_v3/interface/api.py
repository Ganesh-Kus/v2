"""Minimal stdlib HTTP health server (F21, D-26) — no FastAPI dependency."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


def _payload(check: str, status: str) -> bytes:
    return json.dumps({"status": status, "check": check}).encode()


class HealthApp:
    def __init__(self, aggregate: Any | None = None) -> None:
        from tradex_v3.runtime.health import AggregateHealthCheck, ClockHealthCheck

        self._aggregate = aggregate or AggregateHealthCheck([ClockHealthCheck(_SystemClock())])
        self._server: HTTPServer | None = None
        self._server_lock = threading.RLock()
        self._starting = False
        self._shutdown_requested = False

    def request(self, method: str, path: str) -> tuple[int, bytes]:
        if method.upper() != "GET":
            return 405, _payload("method", "method_not_allowed")
        if path == "/health/live":
            return 200, _payload("live", "ok")
        if path == "/health/ready":
            health = self._aggregate.check()
            if health.state.value == "RUNNING":
                return 200, _payload("ready", "ok")
            return 503, _payload("ready", health.state.value)
        return 404, _payload("path", "not_found")

    def serve_forever(self, host: str = "127.0.0.1", port: int = 8080) -> None:
        app = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                status, body = app.request("GET", self.path)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        with self._server_lock:
            self._starting = True
        try:
            server = HTTPServer((host, port), _Handler)
        except Exception:
            with self._server_lock:
                self._starting = False
                self._shutdown_requested = False
            raise
        with self._server_lock:
            self._starting = False
            if self._shutdown_requested:
                self._shutdown_requested = False
                server.server_close()
                return
            self._server = server
        try:
            server.serve_forever()
        finally:
            with self._server_lock:
                if self._server is server:
                    self._server = None
            server.server_close()

    def shutdown(self) -> None:
        """Stop a running server; safe to call before or during startup."""
        with self._server_lock:
            server = self._server
            if server is None:
                if self._starting:
                    self._shutdown_requested = True
                return
        server.shutdown()


class _SystemClock:
    def now(self) -> Any:
        import datetime

        return datetime.datetime.now()


__all__ = ["HealthApp"]
