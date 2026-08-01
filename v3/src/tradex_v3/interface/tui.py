"""TUI + diagnostics (F27, D-26): connectivity probe and console status summary."""

from __future__ import annotations

from typing import Any


def diagnose(runtime: Any) -> dict[str, object]:
    """Connectivity probe over a RuntimeContext."""
    broker = runtime.broker
    connected = bool(getattr(broker, "_connected", False))
    try:
        broker.get_orderbook()
        reachable = True
    except Exception:  # noqa: BLE001 — probe must not raise
        reachable = False
    return {
        "broker_connected": connected,
        "broker_reachable": reachable,
        "session_state": runtime.session.state.value,
        "environment": runtime.config.environment,
        "orders": len(runtime.engine.all_orders()),
        "positions": len(runtime.cache.all_positions()),
    }


def render_status(runtime: Any) -> str:
    report = diagnose(runtime)
    return (
        f"tradex-v3 [{report['environment']}] "
        f"session={report['session_state']} "
        f"broker_connected={report['broker_connected']} "
        f"orders={report['orders']} positions={report['positions']}"
    )


__all__ = ["diagnose", "render_status"]
