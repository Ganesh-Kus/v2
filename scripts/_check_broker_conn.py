"""Probe broker connection state for every registered broker.

Usage: uv run --extra dev python scripts/_check_broker_conn.py
"""
from __future__ import annotations

import sys
import traceback

from brokers.session.broker_session import BrokerSession
from brokers.session.session_factory import available_brokers


def probe(broker: str) -> dict:
    print(f"\n=== BROKER: {broker!r} ===")
    try:
        session = BrokerSession.connect(broker, load_instruments=False)
    except Exception as exc:  # noqa: BLE001
        return {"broker": broker, "ok": False, "error": repr(exc),
                "traceback": traceback.format_exc()}

    try:
        state = session.session_state
        status = session.status
        desc = status.describe()
        print(f"  session_state   : {state}")
        print(f"  status.state    : {desc['state']}")
        print(f"  authenticated   : {desc['authenticated']}")
        print(f"  is_usable       : {desc['is_usable']}")
        print(f"  is_live_ready   : {desc['is_live_ready']}")
        print(f"  orders_enabled  : {desc['orders_enabled']}")
        print(f"  bootstrap_status: {desc['bootstrap_status']}")
        print(f"  transport       : {desc['transport']}")
        # Build a capability snapshot (cheap, no network for paper)
        caps = {}
        try:
            caps = session.broker_capabilities("RELIANCE")
        except Exception as exc:  # noqa: BLE001
            caps = {"cap_error": repr(exc)}
        return {
            "broker": broker,
            "ok": True,
            "session_state": str(state),
            "status_connected": bool(getattr(status, "connected", False)),
            "status_healthy": bool(getattr(status, "healthy", False)),
            "capability_keys": sorted(caps.keys())[:12],
        }
    finally:
        try:
            session.close()
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    print("Available brokers:", available_brokers())
    results = []
    for broker in available_brokers():
        results.append(probe(broker))

    print("\n=== SUMMARY ===")
    all_ok = True
    for r in results:
        if not r["ok"]:
            all_ok = False
            print(f"  {r['broker']:>8}: CRASH -> {r['error']}")
        else:
            connected = r.get("status_connected")
            healthy = r.get("status_healthy")
            flag = "HEALTHY" if healthy else ("CONNECTED" if connected else "DEGRADED/UNCONNECTED")
            print(f"  {r['broker']:>8}: {flag} ({r['session_state']})")


if __name__ == "__main__":
    sys.exit(main())
