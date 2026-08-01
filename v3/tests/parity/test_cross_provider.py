"""WS-N cross-provider parity suite (07 Phase 9, D-27/D-28).

Asserts Paper/Dhan/Upstox return identical v3 domain types through the same
frozen ``BrokerAdapter`` contract, and that Replay + Broker fill sources drive
the same ``ExecutionEngine`` spine with identical receipt/order types. Includes
the WS-N clean-room lint: zero legacy imports across ``v3/src``.
"""

from __future__ import annotations

import ast
import pathlib
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from tradex_v3.adapters.protocols import BrokerAdapter, ExtensionAdapter
from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.brokers.upstox import UpstoxBroker
from tradex_v3.domain import (
    AccountId,
    AccountSnapshot,
    CorrelationId,
    Depth,
    Equity,
    HistoricalSeries,
    Instrument,
    Money,
    OptionChain,
    Order,
    OrderId,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    PortfolioSnapshot,
    Position,
    Price,
    Quantity,
    Quote,
    Timeframe,
    TimeInForce,
)
from tradex_v3.domain.errors import CapabilityNotSupportedError
from tradex_v3.execution.engine import ExecutionEngine
from tradex_v3.execution.fill_sources import BrokerFillSource, ReplayFillSource
from tradex_v3.execution.position_manager import PositionManager
from tradex_v3.execution.trading_cache import TradingCache


def _now() -> datetime:
    return datetime(2026, 7, 31, 10, 30, tzinfo=UTC)


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request(correlation_id: CorrelationId | None = None) -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        correlation_id=correlation_id,
    )


def _super_request() -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        target_price=Price(value=Decimal("110")),
        stop_loss_price=Price(value=Decimal("95")),
        trailing_jump=Price(value=Decimal("2")),
    )


def _quote() -> Quote:
    return Quote(
        instrument=_eq(),
        ltp=Price(value=Decimal("2490.50")),
        bid=Price(value=Decimal("2490.00")),
        ask=Price(value=Decimal("2491.00")),
        volume=100,
        timestamp=_now(),
        exchange="NSE",
        provider="parity",
    )


def _order() -> Order:
    return Order(
        order_id=OrderId(value="parity-1"),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.ACK,
    )


def _position() -> Position:
    return Position(
        instrument=_eq(),
        quantity=Quantity(value=Decimal("10")),
        avg_price=Price(value=Decimal("100")),
        realized_pnl=Money(amount=Decimal("0"), currency="INR"),
        unrealized_pnl=Money(amount=Decimal("5"), currency="INR"),
    )


class _ParityTransport:
    """Fake transport returning canonical v3 domain types for every call."""

    def __init__(self) -> None:
        self._quote = _quote()
        self._order = _order()
        self._account = AccountSnapshot(account_id=AccountId(value="parity"))
        self._portfolio = PortfolioSnapshot(positions=[_position()])
        self._series = HistoricalSeries(
            instrument=_eq(),
            timeframe=Timeframe.D1,
            candles=[],
            start=_now(),
            end=_now(),
        )
        self._chain = OptionChain(underlying=_eq(), _expiries=())

    def connect(self) -> None: ...
    def close(self) -> None: ...

    # orders
    def submit_order(self, request: OrderRequest) -> OrderId:
        return OrderId(value="parity-1")

    def cancel_order(self, order_id: OrderId) -> Order:
        return self._order

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        return self._order

    def get_order(self, order_id: OrderId) -> Order:
        return self._order

    def get_orderbook(self) -> list[Order]:
        return [self._order]

    # portfolio
    def get_positions(self) -> list[Position]:
        return list(self._portfolio.positions)

    def get_holdings(self) -> list[Position]:
        return list(self._portfolio.positions)

    def get_account(self) -> AccountSnapshot:
        return self._account

    def get_portfolio(self) -> PortfolioSnapshot:
        return self._portfolio

    # market data
    def get_quote(self, instrument: Instrument) -> Quote:
        return self._quote

    def ltp(self, instrument: Instrument) -> Price:
        return Price(value=Decimal("2490.50"))

    def depth(self, instrument: Instrument) -> Depth:
        return Depth(instrument=instrument)

    def history(
        self,
        instrument: Instrument,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        return self._series

    def get_option_chain(
        self,
        underlying: Instrument,
        expiry: date | str | None = None,
    ) -> OptionChain:
        return self._chain

    # extensions
    def submit_super_order(self, request: OrderRequest) -> OrderId:
        return OrderId(value="super-1")

    def submit_forever_order(self, request: OrderRequest) -> OrderId:
        return OrderId(value="forever-1")

    def submit_slice_order(
        self,
        request: OrderRequest,
        slices: int,
        interval: object | None,
    ) -> list[OrderId]:
        return [OrderId(value=f"slice-{i}") for i in range(slices)]

    def submit_edis(self, request: OrderRequest) -> OrderId:
        return OrderId(value="edis-1")


# ---------------------------------------------------------------------------
# Provider fixtures
# ---------------------------------------------------------------------------


def _paper() -> PaperBroker:
    broker = PaperBroker()
    broker.set_quote(_eq(), ltp=Price(value=Decimal("2490.50")))
    return broker


def _dhan() -> DhanBroker:
    broker = DhanBroker(transport=_ParityTransport())
    broker.connect()
    return broker


def _upstox() -> UpstoxBroker:
    broker = UpstoxBroker(transport=_ParityTransport())
    broker.connect()
    return broker


_PROVIDERS: list[Callable[[], BrokerAdapter]] = [_paper, _dhan, _upstox]


# ---------------------------------------------------------------------------
# Protocol conformance (identical contract, all providers)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", _PROVIDERS)
def test_all_providers_satisfy_broker_adapter(factory: Callable[[], BrokerAdapter]) -> None:
    assert isinstance(factory(), BrokerAdapter)


def test_extension_adapter_membership_is_truthful() -> None:
    assert isinstance(_dhan(), ExtensionAdapter)  # super/forever/slice/eDIS claimed
    assert isinstance(_upstox(), ExtensionAdapter)  # forever/slice claimed
    assert not isinstance(_paper(), ExtensionAdapter)  # paper claims none


# ---------------------------------------------------------------------------
# Identical return types through the same contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", _PROVIDERS)
def test_market_data_return_types_identical(factory: Callable[[], BrokerAdapter]) -> None:
    broker = factory()
    assert isinstance(broker.get_quote(_eq()), Quote)
    assert isinstance(broker.ltp(_eq()), Price)
    assert isinstance(broker.depth(_eq()), Depth)
    series = broker.history(_eq(), Timeframe.D1, _now(), _now())
    assert isinstance(series, HistoricalSeries)
    assert all(isinstance(i, Instrument) for i in broker.search("RELIANCE"))


@pytest.mark.parametrize("factory", _PROVIDERS)
def test_order_return_types_identical(factory: Callable[[], BrokerAdapter]) -> None:
    broker = factory()
    order_id = broker.submit_order(_request())
    assert isinstance(order_id, OrderId)
    assert isinstance(broker.get_order(order_id), Order)
    assert all(isinstance(o, Order) for o in broker.get_orderbook())


@pytest.mark.parametrize("factory", _PROVIDERS)
def test_portfolio_return_types_identical(factory: Callable[[], BrokerAdapter]) -> None:
    broker = factory()
    # Seed an order so Paper's position projection is non-vacuous (parity P2).
    broker.submit_order(_request())
    positions = broker.get_positions()
    assert len(positions) >= 1
    assert all(isinstance(p, Position) for p in positions)
    assert all(isinstance(p, Position) for p in broker.get_holdings())
    assert isinstance(broker.get_account(), AccountSnapshot)
    assert isinstance(broker.get_portfolio(), PortfolioSnapshot)


def test_option_chain_capability_loud_difference() -> None:
    # Dhan/Upstox claim option chains; paper does not (D-8).
    assert isinstance(_dhan().get_option_chain(_eq()), OptionChain)
    assert isinstance(_upstox().get_option_chain(_eq(), date(2026, 8, 27)), OptionChain)
    with pytest.raises(CapabilityNotSupportedError):
        _paper().get_option_chain(_eq())


def test_extension_return_types_identical() -> None:
    dhan = _dhan()
    assert isinstance(dhan.submit_super_order(_super_request()), OrderId)
    assert isinstance(dhan.submit_forever_order(_request()), OrderId)
    assert all(isinstance(oid, OrderId) for oid in dhan.submit_slice_order(_request(), 3, None))
    assert isinstance(dhan.submit_edis(_request()), OrderId)

    upstox = _upstox()
    assert isinstance(upstox.submit_forever_order(_request()), OrderId)
    with pytest.raises(CapabilityNotSupportedError):
        upstox.submit_super_order(_request())  # not claimed (truthful caps)


# ---------------------------------------------------------------------------
# Replay + Broker fill sources drive the same engine spine (identical types)
# ---------------------------------------------------------------------------


def test_replay_and_broker_fill_sources_share_spine() -> None:
    recorded = Order(
        order_id=OrderId(value="replay-1"),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("10")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.FILLED,
        filled_quantity=Quantity(value=Decimal("10")),
    )
    corr = CorrelationId(value="c-1")
    request = _request(correlation_id=corr)

    cache_b = TradingCache()
    engine_b = ExecutionEngine(
        fill_source=BrokerFillSource(_paper()),
        position_manager=PositionManager(cache_b),
        position_cache=cache_b,
    )
    cache_r = TradingCache()
    engine_r = ExecutionEngine(
        fill_source=ReplayFillSource({corr: recorded}),
        position_manager=PositionManager(cache_r),
        position_cache=cache_r,
    )

    receipt_b = engine_b.submit(request)
    receipt_r = engine_r.submit(request)
    assert type(receipt_b) is type(receipt_r)  # both OrderReceipt
    assert isinstance(engine_b.get_order(receipt_b.order_id), Order)
    assert isinstance(engine_r.get_order(receipt_r.order_id), Order)
    assert engine_b.get_order(receipt_b.order_id).status is OrderStatus.FILLED
    assert engine_r.get_order(receipt_r.order_id).status is OrderStatus.FILLED


# ---------------------------------------------------------------------------
# Clean-room lint: zero legacy imports across v3/src
# ---------------------------------------------------------------------------

_FORBIDDEN_ROOTS = frozenset(
    {
        "src",
        "application",
        "infrastructure",
        "plugins",
        "config",
        "runtime",
        "shared",
        "datalake",
        "interface",
        "tradex",
    }
)


def test_clean_room_zero_legacy_imports() -> None:
    v3_src = pathlib.Path(__file__).resolve().parents[2] / "src"
    violations: list[str] = []
    for path in sorted(v3_src.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in _FORBIDDEN_ROOTS:
                        violations.append(f"{path}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in _FORBIDDEN_ROOTS:
                    violations.append(f"{path}: from {node.module} import ...")
    assert violations == [], "legacy imports found:\n" + "\n".join(violations)
