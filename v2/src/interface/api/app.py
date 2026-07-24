"""Health HTTP surface — FastAPI if installed, else stdlib http.server."""

from __future__ import annotations

import json
from typing import Any

from domain.enums import ComponentState
from infrastructure.observability.health import ComponentHealth
from infrastructure.observability.health_checks import (
    AggregateHealthCheck,
    CacheHealthCheck,
    ClockHealthCheck,
    HealthCheck,
    MessageBusHealthCheck,
)


def _health_payload(kind: str) -> dict[str, str]:
    return {"status": "ok", "check": kind}


def _build_aggregate(message_bus: Any, cache: Any, clock: Any) -> AggregateHealthCheck:
    checks: list[HealthCheck] = []
    if message_bus is not None:
        checks.append(MessageBusHealthCheck(message_bus))
    if cache is not None:
        checks.append(CacheHealthCheck(cache))
    if clock is not None:
        checks.append(ClockHealthCheck(clock))
    return AggregateHealthCheck(checks)


def _serialize_health(health: ComponentHealth) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    for key, value in health.metrics.items():
        if key == "components" and isinstance(value, dict):
            metrics[key] = {cid: _serialize_health(h) for cid, h in value.items()}
        else:
            metrics[key] = value
    return {
        "component_id": health.component_id,
        "state": str(health.state),
        "metrics": metrics,
        "last_error": health.last_error,
    }


def _readiness_payload(aggregate: AggregateHealthCheck) -> tuple[dict[str, Any], int]:
    result = aggregate.check()
    ok = result.state == ComponentState.RUNNING
    payload = {"status": "ok" if ok else "error", "check": "ready", **_serialize_health(result)}
    return payload, 200 if ok else 503


def _make_fastapi_app(message_bus: Any = None, cache: Any = None, clock: Any = None) -> Any:
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    app = FastAPI(title="TradeX", version="0.1.0")
    aggregate = _build_aggregate(message_bus, cache, clock)

    @app.get("/health/live")
    def live() -> JSONResponse:
        # Liveness — process is up. No dependency checks, must stay cheap.
        return JSONResponse(_health_payload("live"))

    @app.get("/health/ready")
    def ready() -> JSONResponse:
        payload, status_code = _readiness_payload(aggregate)
        return JSONResponse(payload, status_code=status_code)

    return app


class HealthApp:
    """Minimal stdlib health server (no FastAPI)."""

    def __init__(self, message_bus: Any = None, cache: Any = None, clock: Any = None) -> None:
        self._aggregate = _build_aggregate(message_bus, cache, clock)

    def request(self, method: str, path: str) -> tuple[int, bytes]:
        if method.upper() != "GET":
            return 405, json.dumps({"status": "method_not_allowed"}).encode()
        if path == "/health/live":
            return 200, json.dumps(_health_payload("live")).encode()
        if path == "/health/ready":
            payload, status_code = _readiness_payload(self._aggregate)
            return status_code, json.dumps(payload).encode()
        return 404, json.dumps({"status": "not_found"}).encode()

    def serve_forever(self, host: str = "127.0.0.1", port: int = 8080) -> None:
        from http.server import BaseHTTPRequestHandler, HTTPServer

        app = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                status, body = app.request("GET", self.path)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
                return

        HTTPServer((host, port), Handler).serve_forever()


def create_app(message_bus: Any = None, cache: Any = None, clock: Any = None) -> Any:
    try:
        return _make_fastapi_app(message_bus, cache, clock)
    except ImportError:
        return HealthApp(message_bus, cache, clock)


# module-level app for uvicorn / ASGI entry
app = create_app()
