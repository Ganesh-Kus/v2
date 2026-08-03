#!/usr/bin/env python3
"""Live broker connection check (G6) — auth-verification probe + funds (no orders).

Mirrors v2's ``tradex.check_connection`` UX: probe-before-mint reuses a valid
durable token (Wave 2), the ``verify_connection()`` funds probe refreshes once
on a token rejection such as DH-906 (Wave 3), and a cooldown-blocked mint prints
``BLOCKED: TOTP cooldown — retry in Ns`` with the typed remaining seconds instead
of a generic FAIL. Read-only: order operations stay gated off.

Usage (from the repository root):
  PYTHONPATH=src python -m tradex_v3.interface.check_connection
  PYTHONPATH=src python -m tradex_v3.interface.check_connection --broker dhan
  PYTHONPATH=src python -m tradex_v3.interface.check_connection --broker upstox
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from tradex_v3.domain.errors import SDKError
from tradex_v3.infra.paths import default_token_state_path, default_totp_cooldown_path
from tradex_v3.infra.totp_cooldown import TotpRateLimitError
from tradex_v3.runtime.live import build_broker_from_env, load_env_file, provider_environment


def _token_path(name: str, environment: str) -> str:
    """The durable token path the live factory will use (env override or default)."""
    if name == "dhan":
        return os.environ.get("DHAN_TOKEN_PATH") or str(default_token_state_path("dhan"))
    prefix = "UPSTOX_SANDBOX_" if environment == "SANDBOX" else "UPSTOX_"
    return os.environ.get(f"{prefix}TOKEN_PATH") or str(default_token_state_path("upstox"))


def _cooldown_path(name: str) -> str:
    return str(default_totp_cooldown_path(name))


def _check(name: str) -> bool:
    """Check one live broker; prints PASS / BLOCKED / FAIL and returns success."""
    print(f"\n=== {name.upper()} ===")
    try:
        broker = build_broker_from_env(name, allow_order_operations=False)
        environment = provider_environment(name.upper())
        print(f"environment={environment}")
        print(f"token_path={_token_path(name, environment)}")
        print(f"cooldown_path={_cooldown_path(name)}")
        broker.connect()
        broker.verify_connection()  # funds probe; refreshes once on token rejection
        account = broker.get_account()
        print(
            f"funds ok currency=INR balance={account.balance.amount} equity={account.equity.amount}"
        )
        positions = broker.get_positions()
        print(f"positions count={len(positions)}")
        broker.close()
        print("PASS")
        return True
    except TotpRateLimitError as exc:
        # Wave 2 guard: never poll — report the broker window and stop.
        print(
            f"BLOCKED: TOTP cooldown — retry in {exc.remaining_seconds:.0f}s "
            f"(do not poll; wait for broker window)"
        )
        return False
    except Exception as exc:  # noqa: BLE001 — diagnostic tool: report, never raise
        print(f"FAIL: {type(exc).__name__}: {exc}")
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check Dhan/Upstox live connectivity")
    parser.add_argument(
        "--broker",
        choices=("dhan", "upstox", "both"),
        default="both",
        help="broker(s) to check (default: both)",
    )
    parser.add_argument(
        "--env-file",
        default=".env.local",
        help="optional KEY=VALUE file to load with override (explicit opt-in)",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse errors exit(2); --help exits 0
        return exc.code if isinstance(exc.code, int) else 2

    env_path = Path(args.env_file)
    if env_path.exists():
        try:
            names = load_env_file(env_path, override=True)
        except (SDKError, OSError, ValueError) as exc:
            # A malformed env file must not produce a traceback — report and continue.
            print(f"env_file=(error — {env_path}: {exc})")
        else:
            print(f"env_file={env_path} ({len(names)} entries)")
    else:
        print(f"env_file=(none — {env_path} not found)")

    brokers = ["dhan", "upstox"] if args.broker == "both" else [args.broker]
    failed = 0
    for name in brokers:
        if not _check(name):
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
