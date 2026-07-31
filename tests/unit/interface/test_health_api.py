"""Health API — /health/live and /health/ready."""

from __future__ import annotations

from interface.api.app import create_app


def test_health_live_returns_200() -> None:
    app = create_app()
    try:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        if isinstance(app, FastAPI):
            resp = TestClient(app).get("/health/live")
            assert resp.status_code == 200
            return
    except ImportError:
        pass

    status, _body = app.request("GET", "/health/live")  # type: ignore[attr-defined]
    assert status == 200


def test_health_ready_returns_200_with_no_components_wired() -> None:
    app = create_app()
    try:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        if isinstance(app, FastAPI):
            resp = TestClient(app).get("/health/ready")
            assert resp.status_code == 200
            assert resp.json()["status"] == "ok"
            return
    except ImportError:
        pass

    status, _body = app.request("GET", "/health/ready")  # type: ignore[attr-defined]
    assert status == 200


def test_health_ready_reports_degraded_message_bus_as_503() -> None:
    from infrastructure.message_bus.bus import MessageBus

    bus = MessageBus(max_queue_size=10)
    bus._inflight = 9  # over the 80% warn threshold -> ERROR

    app = create_app(message_bus=bus)
    try:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        if isinstance(app, FastAPI):
            resp = TestClient(app).get("/health/ready")
            assert resp.status_code == 503
            body = resp.json()
            assert body["status"] == "error"
            assert body["metrics"]["components"]["message_bus"]["state"] == "ERROR"
            return
    except ImportError:
        pass

    status, body = app.request("GET", "/health/ready")  # type: ignore[attr-defined]
    assert status == 503
