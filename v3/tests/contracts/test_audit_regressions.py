"""Audit regression contracts for canonical v3 runtime safety wiring.

These tests lock the high-confidence findings from the 2026-08-01 v3 audit:
boot must not silently substitute PaperBroker for a configured live provider,
the canonical engine must enforce configured risk, PaperBroker state must not be
double-projected, and stop orders must respect trigger semantics.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.config.schema import AppConfig, BrokerConfig, RiskConfig
from tradex_v3.domain import (
    Equity,
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    Price,
    Quantity,
)
from tradex_v3.domain.errors import OrderRejectedError, SDKError
from tradex_v3.runtime.startup import boot


def _equity() -> Equity:
    return Equity.of("NSE", "RELIANCE")


def _request(
    *,
    order_type: OrderType = OrderType.LIMIT,
    price: Decimal | None = Decimal("100"),
    trigger_price: Decimal | None = None,
    quantity: int = 10,
) -> OrderRequest:
    return OrderRequest(
        instrument=_equity(),
        side=OrderSide.BUY,
        order_type=order_type,
        quantity=Quantity(value=Decimal(quantity)),
        price=Price(value=price) if price is not None else None,
        trigger_price=(Price(value=trigger_price) if trigger_price is not None else None),
    )


def test_boot_rejects_broker_runtime_environment_mismatch() -> None:
    config = AppConfig(
        environment="LIVE",
        broker=BrokerConfig(name="paper", environment="PAPER"),
        live_enabled=True,
    )

    with pytest.raises(SDKError, match="environment"):
        boot(config)


def test_boot_rejects_uninjected_non_paper_provider() -> None:
    config = AppConfig(
        environment="SANDBOX",
        broker=BrokerConfig(name="dhan", environment="SANDBOX"),
    )

    with pytest.raises(SDKError, match="explicitly injected"):
        boot(config)


def test_boot_rejects_malformed_custom_provider_injection() -> None:
    class _MalformedDhan:
        provider = "dhan"

        def connect(self) -> None:
            pass

        def close(self) -> None:
            pass

    config = AppConfig(
        environment="SANDBOX",
        broker=BrokerConfig(name="dhan", environment="SANDBOX"),
    )

    with pytest.raises(SDKError, match="does not match"):
        boot(config, broker=_MalformedDhan())


def test_boot_rejects_mismatched_explicit_provider_injection() -> None:
    config = AppConfig(
        environment="PAPER",
        broker=BrokerConfig(name="dhan", environment="PAPER"),
    )

    with pytest.raises(SDKError, match="does not match"):
        boot(config, broker=PaperBroker())


def test_boot_accepts_explicit_provider_injection() -> None:
    config = AppConfig(
        environment="PAPER",
        broker=BrokerConfig(name="paper", environment="PAPER"),
    )
    broker = PaperBroker()

    context = boot(config, broker=broker)

    assert context.broker is broker
    context.session.close()


def test_boot_wires_default_risk_gate_and_kill_switch() -> None:
    config = AppConfig(risk=RiskConfig(kill_switch_default=True))
    context = boot(config)

    with pytest.raises(OrderRejectedError, match="kill switch"):
        context.engine.submit(_request())

    context.session.close()


def test_boot_enforces_configured_max_order_notional() -> None:
    config = AppConfig(risk=RiskConfig(max_order_notional=Decimal("500")))
    context = boot(config)

    with pytest.raises(OrderRejectedError, match="notional"):
        context.engine.submit(_request(quantity=6))

    context.session.close()


def test_boot_preserves_existing_paper_state() -> None:
    broker = PaperBroker(starting_cash=Decimal("100000"))
    existing = broker.submit_order(_request(quantity=2))
    assert broker.get_order(existing).status is OrderStatus.FILLED

    context = boot(AppConfig(), broker=broker)

    assert context.cache is broker.trading_cache
    assert context.cache.get_position(_equity()).quantity.value == 2
    assert broker.get_account().balance.amount == Decimal("99800")
    context.session.close()


def test_boot_paper_projection_uses_one_position_state() -> None:
    broker = PaperBroker(starting_cash=Decimal("100000"))
    context = boot(AppConfig(), broker=broker)

    receipt = context.engine.submit(_request(quantity=10))

    assert receipt.status is OrderStatus.FILLED
    assert len(context.cache.all_positions()) == 1
    assert len(broker.get_positions()) == 1
    assert broker.get_positions()[0].quantity.value == 10
    assert context.cache.get_position(_equity()).quantity.value == 10

    context.session.close()


def test_paper_failed_market_submission_is_not_published() -> None:
    broker = PaperBroker()

    with pytest.raises(ValueError, match="tape quote"):
        broker.submit_order(_request(order_type=OrderType.MARKET, price=None))

    assert broker.get_orderbook() == []


def test_paper_fill_rolls_back_cash_and_positions_on_projection_failure() -> None:
    broker = PaperBroker(starting_cash=Decimal("100000"))
    original_apply = broker._positions.apply  # noqa: SLF001

    def fail_apply(order: object) -> object:
        raise RuntimeError("projection failed")

    broker._positions.apply = fail_apply  # type: ignore[method-assign]  # noqa: SLF001
    with pytest.raises(RuntimeError, match="projection failed"):
        broker.submit_order(_request(quantity=2))

    assert broker.get_account().balance.amount == Decimal("100000")
    assert broker.get_positions() == []
    assert broker.get_orderbook() == []
    broker._positions.apply = original_apply  # type: ignore[method-assign]  # noqa: SLF001


def test_paper_stop_order_waits_for_trigger() -> None:
    broker = PaperBroker()
    broker.set_quote(_equity(), ltp=Price(value=Decimal("100")))

    order_id = broker.submit_order(
        _request(order_type=OrderType.STOP, price=None, trigger_price=Decimal("120"))
    )

    assert broker.get_order(order_id).status is OrderStatus.ACK
    assert broker.get_positions() == []


def test_paper_stop_and_stop_limit_fill_after_trigger() -> None:
    broker = PaperBroker()
    broker.set_quote(_equity(), ltp=Price(value=Decimal("125")))

    stop_id = broker.submit_order(
        _request(order_type=OrderType.STOP, price=None, trigger_price=Decimal("120"))
    )
    stop_limit_id = broker.submit_order(
        _request(
            order_type=OrderType.STOP_LIMIT,
            price=Decimal("110"),
            trigger_price=Decimal("120"),
            quantity=5,
        )
    )

    assert broker.get_order(stop_id).status is OrderStatus.FILLED
    assert broker.get_order(stop_id).price.value == 125
    assert broker.get_order(stop_limit_id).status is OrderStatus.FILLED
    assert broker.get_order(stop_limit_id).price.value == 110


def test_paper_stop_orders_require_trigger_and_limit_price() -> None:
    broker = PaperBroker()

    with pytest.raises(OrderRejectedError, match="trigger_price"):
        broker.submit_order(_request(order_type=OrderType.STOP))
    with pytest.raises(OrderRejectedError, match="trigger_price"):
        broker.submit_order(_request(order_type=OrderType.STOP_LIMIT, price=Decimal("100")))
    with pytest.raises(OrderRejectedError, match="price"):
        broker.submit_order(
            _request(order_type=OrderType.STOP_LIMIT, price=None, trigger_price=Decimal("120"))
        )
