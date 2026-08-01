"""CLI (F21, D-26): quote/order/scanner/health subcommands over a RuntimeContext."""

from __future__ import annotations

import argparse
import sys
from typing import Any


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tradex", description="TradeXV2 v3 CLI")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("health", help="print session/engine health")
    quote = sub.add_parser("quote", help="fetch a quote")
    quote.add_argument("symbol")
    order = sub.add_parser("order", help="place a LIMIT order")
    order.add_argument("--symbol", required=True)
    order.add_argument("--side", choices=["BUY", "SELL"], default="BUY")
    order.add_argument("--quantity", type=int, default=1)
    order.add_argument("--price", type=float, required=True)
    scanner = sub.add_parser("scanner", help="run a scanner")
    scanner.add_argument("--symbols", nargs="*", default=[])
    return parser


def run_cli(argv: list[str] | None = None, runtime: Any | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse errors exit(2)
        code = exc.code if isinstance(exc.code, int) else 2
        return code
    if args.command is None:
        parser.print_help(sys.stderr)
        return 2

    if args.command == "health":
        if runtime is None:
            print("ok")
            return 0
        state = runtime.session.state.value
        print(f"session={state} environment={runtime.config.environment}")
        return 0

    if runtime is None:
        print("no runtime bound")
        return 1

    if args.command == "quote":
        try:
            instrument = runtime.session.equity("NSE", args.symbol)
            quote = runtime.session.market().quote(instrument)
        except KeyError:
            print(f"no quote for {args.symbol}")
            return 0
        except Exception as exc:  # noqa: BLE001 — loud CLI failure
            print(f"quote failed: {exc}")
            return 1
        print(f"{args.symbol} ltp={quote.ltp.value}")
        return 0

    if args.command == "order":
        from decimal import Decimal

        from tradex_v3.domain import OrderRequest, OrderSide, OrderType, Price, Quantity

        instrument = runtime.session.equity("NSE", args.symbol)
        request = OrderRequest(
            instrument=instrument,
            side=OrderSide(args.side),
            order_type=OrderType.LIMIT,
            quantity=Quantity(value=Decimal(args.quantity)),
            price=Price(value=Decimal(str(args.price))),
        )
        try:
            receipt = runtime.session.trade().place_order(request)
        except Exception as exc:  # noqa: BLE001 — loud CLI failure
            print(f"order failed: {exc}")
            return 1
        print(f"order {receipt.order_id.value} status={receipt.status.value}")
        return 0

    if args.command == "scanner":
        from tradex_v3.domain import ScannerDefinition
        from tradex_v3.strategy.scanner import ScannerEngine

        engine = ScannerEngine(runtime.session.market())
        definition = ScannerDefinition(
            universe=[runtime.session.equity("NSE", s) for s in args.symbols],
            conditions=[],
        )
        results = engine.run(definition)
        for result in results:
            print(f"{result.rank} {result.instrument.symbol} score={result.score:.2f}")
        return 0

    parser.print_help(sys.stderr)
    return 2


__all__ = ["run_cli"]
