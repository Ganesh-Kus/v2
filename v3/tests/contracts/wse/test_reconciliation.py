"""WS-E contract tests: reconciliation engine (F25, D-20)."""

from __future__ import annotations

from decimal import Decimal

from tradex_v3.domain import (
    Account,
    AccountId,
    Equity,
    Money,
    Order,
    OrderId,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    Price,
    Quantity,
    TimeInForce,
)
from tradex_v3.execution.engine import ExecutionEngine
from tradex_v3.execution.fill_sources import SimulatedFillSource
from tradex_v3.execution.reconciliation import DriftSeverity, ReconciliationEngine


def _eq() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _order(
    order_id: str = "o-1",
    status: OrderStatus = OrderStatus.FILLED,
    price: int = 100,
    qty: int = 10,
    filled: int = 10,
) -> Order:
    return Order(
        order_id=OrderId(value=order_id),
        instrument=_eq(),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal(qty)),
        price=Price(value=Decimal(price)),
        time_in_force=TimeInForce.DAY,
        status=status,
        filled_quantity=Quantity(value=Decimal(filled)),
    )


def _position(quantity: int = 10, avg: int = 100) -> Position:
    return Position(
        instrument=_eq(),
        quantity=Quantity(value=Decimal(quantity)),
        avg_price=Price(value=Decimal(avg)),
        realized_pnl=Money(amount=Decimal("0"), currency="INR"),
        unrealized_pnl=Money(amount=Decimal("0"), currency="INR"),
    )


def _account(balance: int = 1000, equity: int = 1500) -> Account:
    return Account(
        account_id=AccountId(value="ACC-1"),
        balance=Money(amount=Decimal(balance), currency="INR"),
        margin=Money(amount=Decimal("0"), currency="INR"),
        equity=Money(amount=Decimal(equity), currency="INR"),
    )


def test_compare_orders_identical_is_empty() -> None:
    engine = ReconciliationEngine()
    assert engine.compare_orders([_order()], [_order()]) == []


def test_compare_orders_missing_on_each_side_is_high() -> None:
    engine = ReconciliationEngine()
    missing_local = engine.compare_orders([], [_order()])
    assert missing_local[0].severity is DriftSeverity.HIGH
    assert "missing local order" in missing_local[0].reason

    missing_broker = engine.compare_orders([_order()], [])
    assert missing_broker[0].severity is DriftSeverity.HIGH
    assert "missing broker order" in missing_broker[0].reason


def test_compare_orders_quantity_and_fill_mismatch() -> None:
    engine = ReconciliationEngine()
    qty = engine.compare_orders([_order(qty=10)], [_order(qty=12)])
    assert qty[0].severity is DriftSeverity.HIGH
    assert "quantity mismatch" in qty[0].reason

    filled = engine.compare_orders([_order(filled=10)], [_order(filled=8)])
    assert filled[0].severity is DriftSeverity.HIGH
    assert "filled_quantity mismatch" in filled[0].reason


def test_compare_orders_price_drift_and_status_lag() -> None:
    engine = ReconciliationEngine()
    price = engine.compare_orders([_order(price=100)], [_order(price=105)])
    assert price[0].severity is DriftSeverity.MEDIUM
    assert "price drift" in price[0].reason

    lag = engine.compare_orders(
        [_order(status=OrderStatus.ACK)], [_order(status=OrderStatus.FILLED)]
    )
    assert lag[0].severity is DriftSeverity.LOW
    assert "status lag" in lag[0].reason


def test_compare_positions() -> None:
    engine = ReconciliationEngine()
    assert engine.compare_positions([_position()], [_position()]) == []

    qty = engine.compare_positions([_position(quantity=10)], [_position(quantity=15)])
    assert qty[0].severity is DriftSeverity.HIGH
    assert "quantity mismatch" in qty[0].reason

    avg = engine.compare_positions([_position(avg=100)], [_position(avg=120)])
    assert avg[0].severity is DriftSeverity.MEDIUM
    assert "avg_price drift" in avg[0].reason

    missing = engine.compare_positions([_position()], [])
    assert missing[0].severity is DriftSeverity.HIGH
    assert "missing broker position" in missing[0].reason


def test_compare_funds() -> None:
    engine = ReconciliationEngine()
    assert engine.compare_funds(_account(), _account()) == []

    balance = engine.compare_funds(_account(balance=1000), _account(balance=900))
    assert balance[0].severity is DriftSeverity.HIGH
    assert "balance mismatch" in balance[0].reason

    equity = engine.compare_funds(_account(equity=1500), _account(equity=1600))
    assert equity[0].severity is DriftSeverity.MEDIUM
    assert "equity drift" in equity[0].reason


def test_engine_reconcile_compares_store_vs_broker() -> None:
    engine = ExecutionEngine(fill_source=SimulatedFillSource())
    receipt = engine.submit(
        OrderRequest(
            instrument=_eq(),
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Quantity(value=Decimal("10")),
            price=Price(value=Decimal("100")),
        )
    )
    local = engine.get_order(receipt.order_id)
    assert local is not None
    # Broker reports the identical order -> no drift.
    assert engine.reconcile(broker_orders=[local]) == []
    # Broker knows nothing -> HIGH drift.
    drifts = engine.reconcile(broker_orders=[])
    assert len(drifts) == 1
    assert drifts[0].severity is DriftSeverity.HIGH
