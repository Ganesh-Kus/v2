"""TradeXV3 paper-mode SDK quickstart.

Run from the repository root with::

    PYTHONPATH=v3/src python v3/examples/quickstart.py

The example uses only the in-memory paper broker and never contacts a provider.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.config.schema import AppConfig
from tradex_v3.domain import OHLC, Candle, Price, Quantity, ScannerDefinition, Timeframe
from tradex_v3.runtime.startup import boot
from tradex_v3.strategy.buy_and_hold import BuyAndHold


def main() -> None:
    broker = PaperBroker(starting_cash=Decimal("100000"))
    runtime = boot(AppConfig(environment="PAPER"), broker=broker)
    instrument = runtime.session.equity("NSE", "RELIANCE")

    broker.set_quote(
        instrument,
        ltp=Price(value=Decimal("2500")),
        bid=Price(value=Decimal("2499")),
        ask=Price(value=Decimal("2501")),
    )
    quote = runtime.session.market().quote(instrument)
    print(f"quote: {quote.instrument.symbol} ltp={quote.ltp.value}")

    scan = runtime.session.scanner().top(
        ScannerDefinition(universe=[instrument]),
        limit=5,
    )
    print(f"scanner: {[(result.instrument.symbol, result.score) for result in scan]}")

    submitted = []
    strategy = BuyAndHold(
        order_callback=lambda request: submitted.append(runtime.engine.submit(request)),
        instrument=instrument,
        quantity=1,
    )
    candle = Candle(
        instrument=instrument,
        timeframe=Timeframe.D1,
        ohlc=OHLC(
            open=quote.ltp,
            high=quote.ltp,
            low=quote.ltp,
            close=quote.ltp,
        ),
        volume=Quantity(value=Decimal("1000")),
        timestamp=datetime.now(UTC),
    )
    strategy.on_bar(candle)

    print(f"receipt: {submitted[0].status.value}")
    print(f"positions: {len(runtime.cache.all_positions())}")
    runtime.session.close()


if __name__ == "__main__":
    main()
