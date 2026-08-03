"""Credential-gated read-only REST smoke for v3 Dhan and Upstox.

The caller supplies only a canonical symbol and exchange. On ``connect()``, the
live broker downloads its provider instrument master and privately registers the
Dhan ``securityId`` or Upstox ``instrument_key`` mapping. Native identifiers are
never accepted on this command line and unresolved symbols fail closed.

Example::

    PYTHONPATH=src python examples/live_readonly_smoke.py \
        --provider dhan --env-file /workspaces/v2/.env.local \
        --symbol RELIANCE --exchange NSE

    PYTHONPATH=src python examples/live_readonly_smoke.py \
        --provider upstox --env-file /workspaces/v2/.env.local \
        --symbol RELIANCE --exchange NSE
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from tradex_v3.domain import Instrument, Timeframe
from tradex_v3.runtime.live import (
    build_dhan_from_env,
    build_upstox_from_env,
    load_env_file,
)


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("dhan", "upstox"), required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--symbol", default="RELIANCE")
    parser.add_argument("--exchange", default="NSE")
    parser.add_argument("--expiry", type=date.fromisoformat)
    parser.add_argument(
        "--include-option-chain",
        action="store_true",
        help="also probe option-chain reads; requires --expiry",
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    return parser.parse_args()


def _record(results: list[dict[str, object]], operation: str, action: Any) -> None:
    try:
        value = action()
    except Exception as exc:  # noqa: BLE001 — report type only, never provider payload
        results.append({"operation": operation, "ok": False, "error": type(exc).__name__})
        return
    if isinstance(value, list):
        detail: dict[str, object] = {"count": len(value)}
    elif hasattr(value, "candles"):
        detail = {"type": type(value).__name__, "count": len(value.candles)}
    elif hasattr(value, "pairs"):
        detail = {"type": type(value).__name__, "count": len(value.pairs)}
    else:
        detail = {"type": type(value).__name__}
    results.append({"operation": operation, "ok": True, **detail})


def _resolve_instrument(broker: Any, symbol: str, exchange: str) -> Instrument:
    requested_symbol = symbol.strip().upper()
    requested_exchange = exchange.strip().upper()
    matches = [
        instrument
        for instrument in broker.search(requested_symbol)
        if instrument.symbol.upper() == requested_symbol
        and instrument.exchange.value == requested_exchange
        and broker.registry.provider_key(instrument.instrument_id)
    ]
    if not matches:
        raise SystemExit(
            "instrument was not found in the provider master: "
            f"{requested_exchange}:{requested_symbol}"
        )
    if len(matches) > 1:
        raise SystemExit(
            "instrument is ambiguous in the provider master; supply a more specific "
            "canonical symbol"
        )
    return matches[0]


def main() -> int:
    args = _args()
    if args.include_option_chain and args.expiry is None:
        raise SystemExit("--expiry is required with --include-option-chain")

    # Explicit, process-local load. boot() never discovers this file implicitly.
    load_env_file(args.env_file)
    if args.provider == "dhan":
        broker = build_dhan_from_env(allow_order_operations=False, timeout=args.timeout)
    else:
        broker = build_upstox_from_env(allow_order_operations=False, timeout=args.timeout)

    results: list[dict[str, object]] = []
    broker.connect()
    try:
        instrument = _resolve_instrument(broker, args.symbol, args.exchange)
        now = datetime.now(UTC)
        _record(results, "search", lambda: broker.search(args.symbol))
        _record(results, "quote", lambda: broker.get_quote(instrument))
        _record(results, "ltp", lambda: broker.ltp(instrument))
        _record(results, "depth", lambda: broker.depth(instrument))
        _record(
            results,
            "history",
            lambda: broker.history(instrument, Timeframe.D1, now - timedelta(days=7), now),
        )
        _record(results, "positions", broker.get_positions)
        _record(results, "holdings", broker.get_holdings)
        _record(results, "account", broker.get_account)
        _record(results, "portfolio", broker.get_portfolio)
        if args.include_option_chain:
            _record(
                results,
                "option_chain",
                lambda: broker.get_option_chain(instrument, args.expiry),
            )
    finally:
        broker.close()

    print(json.dumps({"provider": args.provider, "read_only": True, "results": results}))
    return 0 if all(bool(row["ok"]) for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
