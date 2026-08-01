"""WS-I contract tests: PaperBroker satisfies BrokerAdapter and runs end-to-end (F18, D-21)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from tradex_v3.adapters.capabilities import paper_capabilities
from tradex_v3.adapters.protocols import BrokerAdapter, ExtensionAdapter
from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.domain import (
    Equity,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    Price,
    Quantity,
    Timeframe,
)
from tradex_v3.domain.errors import CapabilityNotSupportedError, OrderRejectedError
from tradex_v3.execution.engine import ExecutionEngine
from tradex_v3.execution.fill_sources import BrokerFillSource
from tradex_v3.execution.position_manager import PositionManager
from tradex_v3.execution.trading_cache import TradingCache
from tradex_v3.sdk.session import TradingSession


def _now() -> datetime:
    return datetime(2026, 7, 31, 10, 30, tzinfo=UTC)


_DEFAULT_PRICE = Price(value=Decimal("100"))


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request(
    order_type: OrderType = OrderType.LIMIT,
    price: Price | None = _DEFAULT_PRICE,
    quantity: int = 10,
) -> OrderRequest:
    return OrderRequest(
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=order_type,
        quantity=Quantity(value=Decimal(quantity)),
        price=price,
    )


# ---------------------------------------------------------------------------
# Protocol + capabilities conformance
# ---------------------------------------------------------------------------


def test_paper_broker_satisfies_broker_adapter_protocol() -> None:
    assert isinstance(PaperBroker(), BrokerAdapter)


def test_paper_broker_is_not_an_extension_adapter() -> None:
    # Paper claims no super/forever/slice/eDIS capabilities (F18 conservative).
    assert not isinstance(PaperBroker(), ExtensionAdapter)


def test_paper_capabilities_are_truthful() -> None:
    broker = PaperBroker()
    assert broker.capabilities == paper_capabilities()
    assert broker.capabilities.supports_kill_switch is True
    assert broker.capabilities.supports_super_order is False


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


def test_connect_close_lifecycle() -> None:
    broker = PaperBroker()
    broker.connect()
    broker.close()
    with pytest.raises(RuntimeError):
        broker.get_orderbook()  # disconnected => loud


# ---------------------------------------------------------------------------
# Orders — auto-fill simulation
# ---------------------------------------------------------------------------


def test_submit_limit_auto_fills() -> None:
    broker = PaperBroker()
    order_id = broker.submit_order(_request())
    order = broker.get_order(order_id)
    assert order.status is OrderStatus.FILLED
    assert order.filled_quantity.value == 10
    assert order.price.value == 100


def test_market_order_fills_at_tape_ltp() -> None:
    broker = PaperBroker()
    broker.set_quote(_eq(), ltp=Price(value=Decimal("2500")))
    order_id = broker.submit_order(_request(order_type=OrderType.MARKET, price=None))
    order = broker.get_order(order_id)
    assert order.status is OrderStatus.FILLED
    assert order.price.value == 2500


def test_market_order_without_quote_raises() -> None:
    broker = PaperBroker()
    with pytest.raises(ValueError):
        broker.submit_order(_request(order_type=OrderType.MARKET, price=None))


def test_cancel_on_auto_filled_order_is_rejected() -> None:
    broker = PaperBroker()
    order_id = broker.submit_order(_request())
    with pytest.raises(OrderRejectedError):
        broker.cancel_order(order_id)


def test_auto_fill_off_allows_cancel_and_modify() -> None:
    broker = PaperBroker(auto_fill=False)
    order_id = broker.submit_order(_request())
    assert broker.get_order(order_id).status is OrderStatus.ACK
    cancelled = broker.cancel_order(order_id)
    assert cancelled.status is OrderStatus.CANCELLED

    other = broker.submit_order(_request())
    modified = broker.modify_order(other, _request(quantity=5))
    assert modified.status is OrderStatus.ACK
    assert modified.quantity.value == 5


def test_get_orderbook_lists_placed_orders() -> None:
    broker = PaperBroker()
    broker.submit_order(_request())
    broker.submit_order(_request(quantity=5))
    assert len(broker.get_orderbook()) == 2


# ---------------------------------------------------------------------------
# Portfolio + account
# ---------------------------------------------------------------------------


def test_fills_project_positions_and_cash() -> None:
    broker = PaperBroker(starting_cash=Decimal("100000"))
    broker.submit_order(_request())  # BUY 10 @ 100
    positions = broker.get_positions()
    assert len(positions) == 1
    assert positions[0].quantity.value == 10
    assert positions[0].avg_price.value == 100
    assert broker.get_account().balance.amount == Decimal("99000")
    portfolio = broker.get_portfolio()
    assert len(portfolio.positions) == 1
    assert portfolio.account.balance.amount == Decimal("99000")


# ---------------------------------------------------------------------------
# Market data
# ---------------------------------------------------------------------------


def test_quote_tape_and_search() -> None:
    broker = PaperBroker()
    broker.set_quote(_eq(), ltp=Price(value=Decimal("2500")))
    quote = broker.get_quote(_eq())
    assert quote.ltp.value == 2500
    assert isinstance(broker.ltp(_eq()), Price)
    assert broker.search("RELIANCE") == [_eq()]
    assert broker.search("TCS") == []
    series = broker.history(_eq(), Timeframe.D1, _now(), _now())
    assert len(series.candles) == 0  # paper has no historical tape


def test_option_chain_is_capability_loud() -> None:
    broker = PaperBroker()
    with pytest.raises(CapabilityNotSupportedError):
        broker.get_option_chain(_eq())


# ---------------------------------------------------------------------------
# End-to-end: TradingSession and ExecutionEngine
# ---------------------------------------------------------------------------


def test_end_to_end_trading_session() -> None:
    broker = PaperBroker()
    session = TradingSession(broker)
    session.start()
    receipt = session.trade().place_order(_request())
    assert receipt.order_id.value.startswith("paper-")
    assert broker.get_order(receipt.order_id).status is OrderStatus.FILLED
    session.close()
    assert broker._connected is False  # noqa: SLF001


def test_end_to_end_execution_engine_via_broker_fill_source() -> None:
    broker = PaperBroker()
    broker.set_quote(_eq(), ltp=Price(value=Decimal("100")))
    cache = TradingCache()
    engine = ExecutionEngine(
        fill_source=BrokerFillSource(broker),
        position_manager=PositionManager(cache),
        position_cache=cache,
    )
    receipt = engine.submit(_request())
    assert receipt.status is OrderStatus.FILLED
    assert cache.get_position(_eq()).quantity.value == 10
