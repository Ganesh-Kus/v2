"""PaperBroker — in-memory market simulation (F18, D-21).

Implements the frozen ``BrokerAdapter`` protocol with ``paper_capabilities()``
(truthful, conservative — deliberately NOT an ``ExtensionAdapter``). No network
I/O: orders auto-fill against a seeded tape, positions project through the
execution ``PositionManager`` over an internal ``TradingCache``, and a cash
ledger honours ``starting_cash``.
"""

from __future__ import annotations

import threading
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
        cache: TradingCache | None = None,
        project_positions: bool = True,
    ) -> None:
        self.capabilities = paper_capabilities()
        self._auto_fill = auto_fill
        self._project_positions = project_positions
        self._cash = starting_cash if starting_cash is not None else _PAPER_STARTING_CASH
        self._quotes: dict[str, Quote] = {}
        self._instruments: dict[str, Instrument] = {}
        self._orders: dict[str, Order] = {}
        self._cache = cache or TradingCache()
        self._positions = PositionManager(self._cache)
        self._connected = False
        self._state_lock = threading.RLock()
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
        with self._state_lock:
            self._require_connected()
            return self._submit_order_locked(request)

    def _submit_order_locked(self, request: OrderRequest) -> OrderId:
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
            target_price=request.target_price,
            stop_loss_price=request.stop_loss_price,
            trailing_jump=request.trailing_jump,
        )
        if request.order_type in (OrderType.STOP, OrderType.STOP_LIMIT):
            if request.trigger_price is None:
                raise OrderRejectedError(f"{request.order_type.value} requires trigger_price")
            if request.order_type is OrderType.STOP_LIMIT and request.price is None:
                raise OrderRejectedError("STOP_LIMIT requires price")
        order = order.transition_to(OrderStatus.ACK)
        self._register(request.instrument)
        if self._auto_fill and self._can_fill(order):
            # Fill before publishing the order so a missing tape price cannot
            # leave a phantom ACK order behind.
            self._fill_order(order)
        else:
            self._orders[order_id.value] = order
        return order_id

    def cancel_order(self, order_id: OrderId) -> Order:
        with self._state_lock:
            self._require_connected()
            order = self._get_order(order_id)
            # The frozen state machine raises OrderRejectedError on FILLED/
            # CANCELLED/REJECTED (no legal transition out of a terminal status).
            cancelled = order.transition_to(OrderStatus.CANCELLED)
            self._orders[order_id.value] = cancelled
            return cancelled

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        with self._state_lock:
            self._require_connected()
            order = self._get_order(order_id)
            if order.status in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED):
                raise OrderRejectedError(f"cannot modify order in {order.status.value} status")
            modified = replace(
                order,
                price=request.price,
                quantity=request.quantity,
                target_price=request.target_price,
                stop_loss_price=request.stop_loss_price,
                trailing_jump=request.trailing_jump,
            )
            self._orders[order_id.value] = modified
            return modified

    def get_order(self, order_id: OrderId) -> Order:
        with self._state_lock:
            self._require_connected()
            return self._get_order(order_id)

    def get_orderbook(self) -> list[Order]:
        with self._state_lock:
            self._require_connected()
            return list(self._orders.values())

    def _get_order(self, order_id: OrderId) -> Order:
        order = self._orders.get(order_id.value)
        if order is None:
            raise KeyError(f"unknown order {order_id.value}")
        return order

    # -- portfolio ---------------------------------------------------------------

    def get_positions(self) -> list[Position]:
        with self._state_lock:
            return self._cache.all_positions()

    def get_holdings(self) -> list[Position]:
        # Paper has no overnight distinction — holdings == positions.
        return self.get_positions()

    def get_account(self) -> AccountSnapshot:
        with self._state_lock:
            return AccountSnapshot(
                account_id=AccountId(value="paper"),
                balance=Money(amount=self._cash, currency=_CURRENCY),
                margin=Money(amount=Decimal(0), currency=_CURRENCY),
                equity=Money(amount=self._cash, currency=_CURRENCY),
            )

    def get_portfolio(self) -> PortfolioSnapshot:
        with self._state_lock:
            return PortfolioSnapshot(
                positions=self._cache.all_positions(),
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
        with self._state_lock:
            self._set_quote_locked(instrument, ltp=ltp, bid=bid, ask=ask)

    def _set_quote_locked(
        self,
        instrument: Instrument,
        *,
        ltp: Price | None,
        bid: Price | None,
        ask: Price | None,
    ) -> None:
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
        if self._auto_fill:
            for order in list(self._orders.values()):
                if (
                    order.instrument.instrument_id == instrument.instrument_id
                    and order.status is OrderStatus.ACK
                    and self._can_fill(order)
                ):
                    self._fill_order(order)

    def get_quote(self, instrument: Instrument) -> Quote:
        with self._state_lock:
            quote = self._quotes.get(str(instrument.instrument_id))
        if quote is None:
            raise KeyError(f"no quote seeded for {instrument.instrument_id}")
        return quote

    def ltp(self, instrument: Instrument) -> Price:
        with self._state_lock:
            return self.get_quote(instrument).ltp

    def depth(self, instrument: Instrument) -> Depth:
        with self._state_lock:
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

    def get_option_chain(
        self,
        underlying: Instrument,
        expiry: object | None = None,
    ) -> OptionChain:
        # Capability-loud per D-8: paper claims no option chain.
        raise CapabilityNotSupportedError("paper broker does not support option chains")

    def search(self, query: str) -> list[Instrument]:
        with self._state_lock:
            q = query.strip().upper()
            return [i for i in self._instruments.values() if q in i.symbol.upper()]

    # -- instruments -----------------------------------------------------------------

    def load_instruments(self) -> None:
        """Documented no-op — paper has no external instrument source (D-21)."""

    # -- internals --------------------------------------------------------------------

    def _register(self, instrument: Instrument) -> None:
        self._instruments[str(instrument.instrument_id)] = instrument

    def _can_fill(self, order: Order) -> bool:
        if order.order_type not in (OrderType.STOP, OrderType.STOP_LIMIT):
            return True
        quote = self._quotes.get(str(order.instrument.instrument_id))
        trigger = order.trigger_price
        if quote is None or trigger is None:
            return False
        if order.side is OrderSide.BUY:
            return quote.ltp.value >= trigger.value
        return quote.ltp.value <= trigger.value

    def _fill_price(self, order: Order) -> Price:
        if order.order_type in (OrderType.LIMIT, OrderType.STOP_LIMIT):
            if order.price is None:
                raise OrderRejectedError(f"{order.order_type.value} requires price")
            return order.price
        quote = self._quotes.get(str(order.instrument.instrument_id))
        if quote is None:
            raise ValueError("market or triggered stop order requires a tape quote")
        return quote.ltp

    def _fill_order(self, order: Order) -> None:
        filled = order.transition_to(OrderStatus.FILLED)
        filled = replace(
            filled,
            price=self._fill_price(order),
            filled_quantity=order.quantity,
        )
        cash_before = self._cash
        cache_before = self._cache.snapshot()
        try:
            self._apply_fill(filled)
        except Exception:
            # Keep cash and OMS projection atomic if position application fails.
            self._cash = cash_before
            self._cache.restore(cache_before)
            raise
        self._orders[order.order_id.value] = filled

    def _apply_fill(self, order: Order) -> None:
        """Update the cash ledger and optionally project the position (D-21)."""
        if order.price is None:
            raise ValueError("filled paper order requires a price")
        notional = order.price.value * order.filled_quantity.value
        if order.side is OrderSide.BUY:
            self._cash -= notional
        else:
            self._cash += notional
        if self._project_positions:
            self._positions.apply(order)

    @property
    def owns_position_projection(self) -> bool:
        """Whether this adapter applies filled orders to its own OMS cache."""
        return self._project_positions

    @property
    def synchronous_fill(self) -> bool:
        """Paper fills are deterministic; live adapters must not use read-after-write."""
        return True

    @property
    def trading_cache(self) -> TradingCache:
        """The broker-owned projection cache used by runtime boot."""
        return self._cache

    def configure_runtime_cache(self, cache: TradingCache) -> None:
        """Use a runtime OMS cache while preserving existing projected state."""
        if cache is self._cache:
            self._project_positions = False
            return
        snapshot = self._cache.snapshot()
        cache.restore(snapshot)
        self._cache = cache
        self._positions = PositionManager(cache)
        self._project_positions = False


__all__ = ["PaperBroker"]
