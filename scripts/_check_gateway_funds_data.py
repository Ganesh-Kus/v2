"""Exercise the real gateway paths that `tradex ui doctor` uses:

  PortfolioCheck -> refresh_account(session).funds / positions / holdings
  MarketDataCheck -> refresh_quote / fetch_depth / fetch_history

Runs directly (no TUI) so it works headless.

Usage: uv run --extra dev python scripts/_check_gateway_funds_data.py
"""
from __future__ import annotations

import sys
import traceback

from interface.ui.services.active_session import get_active_session
from interface.ui.services.broker_service import BrokerService
from interface.ui.services.market_access import (
    fetch_depth,
    fetch_history,
    refresh_account,
    refresh_quote,
)

BROKER = "dhan"
SYMBOL = "RELIANCE"


def main() -> int:
    bs = BrokerService()
    bs.set_active_broker(BROKER)
    session = get_active_session(bs)
    try:
        # ── Portfolio (gateway.funds / positions / holdings) ──
        print("── Portfolio (gateway) ──")
        acct = refresh_account(session)
        positions = list(acct.positions)
        holdings = list(acct.holdings)
        balance = acct.funds
        print(f"  positions : {len(positions)} open")
        print(f"  holdings  : {len(holdings)}")
        if balance is not None:
            avail = getattr(balance, "available_balance", None)
            sod = getattr(balance, "sod_limit", None)
            print(f"  funds     : available={avail!r} sod_limit={sod!r}")
        else:
            print("  funds     : None")

        # ── Market data (gateway quote / depth / history) ──
        print(f"\n── Market data for {SYMBOL} (gateway) ──")
        q = refresh_quote(session, SYMBOL)
        if q is not None and getattr(q, "ltp", 0) > 0:
            print(f"  quote  : LTP={q.ltp:.2f} O={q.open:.2f} H={q.high:.2f} "
                  f"L={q.low:.2f} C={q.close:.2f} Vol={q.volume:,}")
        else:
            print(f"  quote  : {q!r}")

        depth = fetch_depth(session, SYMBOL)
        if depth is not None:
            nb = len(getattr(depth, "bids", None) or [])
            na = len(getattr(depth, "asks", None) or [])
            print(f"  depth  : {nb} bid(s), {na} ask(s)")
        else:
            print("  depth  : None")

        hist = fetch_history(session, SYMBOL, days=5)
        n = getattr(hist, "bar_count", None)
        if n is None and hasattr(hist, "__len__"):
            n = len(hist)
        print(f"  history: {n} candles")
        return 0
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
