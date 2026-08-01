"""PaperBroker — in-memory market simulation (F18, D-21).

Implements the frozen ``BrokerAdapter`` protocol with ``paper_capabilities()``
(truthful, conservative — deliberately NOT an ``ExtensionAdapter``). No network
I/O: orders auto-fill against a seeded tape, positions project through the
execution ``PositionManager`` over an internal ``TradingCache``, and a cash
ledger honours ``starting_cash``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from tradex_v3.adapters.capabilities import paper_capabilities
from tradex_v3.domain.enums import OrderSide, OrderStatus, OrderType, Timeframe
from tradex_v3.domain.errors import CapabilityNotSupportedError, OrderRejectedError
from tradex_v3.domain.execution import (
    Account,
    AccountSnapshot,
    Order,
    OrderRequest,
    PortfolioSnapshot,
    Position,
)
from tradex_v3.domain.instruments import Instrument
from tradex_v3.domain.market import Depth, HistoricalSeries, Quote
from tradex_v3.domain.options import OptionChain
from tradex_v3.domain.value_objects import AccountId, Money, OrderId, Price, Quantity
from tradex_v3.execution.position_manager import PositionManager
from tradex_v3.execution.trading_cache import TradingCache

_PAPER_STARTING_CASH = Decimal("100000")
_CURRENCY = "INR"
_DEPTH_SIZE = Quantity(value=Decimal(100))


class PaperBroker:
    """Satisfies ``BrokerAdapter``; connected on construction (legacy parity)."""

    def __init__(
        self,
        starting_cash: Decimal | None = None,
        auto_fill: bool = True,
    ) -> None:
        self.capabilities = paper_capabilities()
        self._auto_fill = auto_fill
        self._cash = starting_cash if starting_cash is not None else _PAPER_STARTING_CASH
        self._quotes: dict[str, Quote] = {}
        self._instruments: dict[str, Instrument] = {}
        self._orders: dict[str, Order] = {}
        self._cache = TradingCache()
        self._positions = PositionManager(self._cache)
        self._connected = False
        self.connect()  # paper broker is connected on construction

    # -- lifecycle ---------------------------------------------------------------

    def connect(self) -> None:
        self._connected = True

    def close(self) -> None:
        self._connected = False

    def _require_connected(self) -> None:
        if not self._connected:
            raise RuntimeError("paper broker not connected")

    # -- orders -------------------------------------------------------------------

    def submit_order(self, request: OrderRequest) -> OrderId:
        self._require_connected()
        order_id = OrderId(value=f"paper-{uuid4().hex[:12]}")
        order = Order(
            order_id=order_id,
            instrument=request.instrument,
            side=request.side,
            order_type=request.order_type,
            quantity=request.quantity,
            price=request.price,
            time_in_force=request.time_in_force,
            status=OrderStatus.PENDING,
            correlation_id=request.correlation_id,
            trigger_price=request.trigger_price,
            product_type=request.product_type,
            tag=request.tag,
        )
        order = order.transition_to(OrderStatus.ACK)
        self._register(request.instrument)
        if self._auto_fill:
            fill_price = self._fill_price(request)
            order = order.transition_to(OrderStatus.FILLED)
            order = replace(order, price=fill_price, filled_quantity=request.quantity)
            self._apply_fill(order)
        self._orders[order_id.value] = order
        return order_id

    def cancel_order(self, order_id: OrderId) -> Order:
        self._require_connected()
        order = self._get_order(order_id)
        # The frozen state machine raises OrderRejectedError on FILLED/CANCELLED/
        # REJECTED (no legal transition out of a terminal status).
        cancelled = order.transition_to(OrderStatus.CANCELLED)
        self._orders[order_id.value] = cancelled
        return cancelled

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        self._require_connected()
        order = self._get_order(order_id)
        if order.status in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED):
            raise OrderRejectedError(f"cannot modify order in {order.status.value} status")
        modified = replace(order, price=request.price, quantity=request.quantity)
        self._orders[order_id.value] = modified
        return modified

    def get_order(self, order_id: OrderId) -> Order:
        return self._get_order(order_id)

    def get_orderbook(self) -> list[Order]:
        self._require_connected()
        return list(self._orders.values())

    def _get_order(self, order_id: OrderId) -> Order:
        order = self._orders.get(order_id.value)
        if order is None:
            raise KeyError(f"unknown order {order_id.value}")
        return order

    # -- portfolio ---------------------------------------------------------------

    def get_positions(self) -> list[Position]:
        return self._cache.all_positions()

    def get_holdings(self) -> list[Position]:
        # Paper has no overnight distinction — holdings == positions.
        return self.get_positions()

    def get_account(self) -> AccountSnapshot:
        return AccountSnapshot(
            account_id=AccountId(value="paper"),
            balance=Money(amount=self._cash, currency=_CURRENCY),
            margin=Money(amount=Decimal(0), currency=_CURRENCY),
            equity=Money(amount=self._cash, currency=_CURRENCY),
        )

    def get_portfolio(self) -> PortfolioSnapshot:
        return PortfolioSnapshot(
            positions=self.get_positions(),
            account=Account(
                account_id=AccountId(value="paper"),
                balance=Money(amount=self._cash, currency=_CURRENCY),
                margin=Money(amount=Decimal(0), currency=_CURRENCY),
                equity=Money(amount=self._cash, currency=_CURRENCY),
            ),
        )

    # -- market data ----------------------------------------------------------------

    def set_quote(
        self,
        instrument: Instrument,
        *,
        ltp: Price | None = None,
        bid: Price | None = None,
        ask: Price | None = None,
    ) -> None:
        """Seed the tape for an instrument. ``ltp`` is used for MARKET fills."""
        if ltp is None and bid is not None and ask is not None:
            ltp = Price(value=(bid.value + ask.value) / Decimal(2))
        if ltp is None:
            raise ValueError("set_quote requires ltp (or both bid and ask)")
        self._register(instrument)
        self._quotes[str(instrument.instrument_id)] = Quote(
            instrument=instrument,
            ltp=ltp,
            bid=bid,
            ask=ask,
            timestamp=datetime.now(UTC),
            exchange=instrument.exchange.value,
            provider="paper",
        )

    def get_quote(self, instrument: Instrument) -> Quote:
        quote = self._quotes.get(str(instrument.instrument_id))
        if quote is None:
            raise KeyError(f"no quote seeded for {instrument.instrument_id}")
        return quote

    def ltp(self, instrument: Instrument) -> Price:
        return self.get_quote(instrument).ltp

    def depth(self, instrument: Instrument) -> Depth:
        quote = self._quotes.get(str(instrument.instrument_id))
        if quote is None:
            return Depth(instrument=instrument, bids=(), asks=())
        bids = () if quote.bid is None else ((quote.bid, _DEPTH_SIZE),)
        asks = () if quote.ask is None else ((quote.ask, _DEPTH_SIZE),)
        return Depth(instrument=instrument, bids=bids, asks=asks, timestamp=datetime.now(UTC))

    def history(
        self,
        instrument: Instrument,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        # Paper has no historical tape (D-21).
        return HistoricalSeries(
            instrument=instrument,
            timeframe=timeframe,
            candles=[],
            start=start,
            end=end,
        )

    def get_option_chain(self, underlying: Instrument) -> OptionChain:
        # Capability-loud per D-8: paper claims no option chain.
        raise CapabilityNotSupportedError("paper broker does not support option chains")

    def search(self, query: str) -> list[Instrument]:
        q = query.strip().upper()
        return [i for i in self._instruments.values() if q in i.symbol.upper()]

    # -- instruments -----------------------------------------------------------------

    def load_instruments(self) -> None:
        """Documented no-op — paper has no external instrument source (D-21)."""

    # -- internals --------------------------------------------------------------------

    def _register(self, instrument: Instrument) -> None:
        self._instruments[str(instrument.instrument_id)] = instrument

    def _fill_price(self, request: OrderRequest) -> Price:
        if request.order_type == OrderType.LIMIT and request.price is not None:
            return request.price
        quote = self._quotes.get(str(request.instrument.instrument_id))
        if quote is None:
            raise ValueError(
                "market order requires a tape quote (seed with set_quote)"
            )
        return quote.ltp

    def _apply_fill(self, order: Order) -> None:
        """Update the cash ledger and project the position (D-21)."""
        notional = order.price.value * order.filled_quantity.value
        if order.side is OrderSide.BUY:
            self._cash -= notional
        else:
            self._cash += notional
        self._positions.apply(order)


__all__ = ["PaperBroker"]
