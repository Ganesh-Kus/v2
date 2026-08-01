"""WS-E contract tests: fee calculator + pricing services (F24, D-19)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tradex_v3.domain import OrderSide
from tradex_v3.execution.fees import FeeBreakdown, FeeCalculator, PricingService


def _delivery_sell() -> FeeBreakdown:
    return FeeCalculator.equity_delivery(
        side=OrderSide.SELL,
        price=Decimal("100"),
        quantity=Decimal("10"),
    )


def test_delivery_buy_has_no_stt() -> None:
    fees = FeeCalculator.equity_delivery(
        side=OrderSide.BUY,
        price=Decimal("100"),
        quantity=Decimal("10"),
    )
    assert fees.stt == Decimal("0")
    assert fees.brokerage == Decimal("0.30")
    assert fees.exchange == Decimal("0.03")
    assert fees.gst == Decimal("0.06")
    assert fees.total == Decimal("0.39")


def test_delivery_sell_charges_stt() -> None:
    fees = _delivery_sell()
    assert fees.stt == Decimal("1.00")  # 0.1% of 1000 turnover
    assert fees.total == Decimal("1.39")


def test_intraday_sell_charges_reduced_stt() -> None:
    fees = FeeCalculator.equity_intraday(
        side=OrderSide.SELL,
        price=Decimal("100"),
        quantity=Decimal("10"),
    )
    assert fees.stt == Decimal("0.25")  # 0.025% of 1000 turnover


def test_brokerage_is_capped() -> None:
    fees = FeeCalculator.equity_delivery(
        side=OrderSide.SELL,
        price=Decimal("100000"),
        quantity=Decimal("10"),
    )
    assert fees.brokerage == Decimal("20.00")
    assert fees.total == fees.stt + fees.brokerage + fees.exchange + fees.gst


def test_fee_breakdown_total_property() -> None:
    fees = _delivery_sell()
    assert fees.total == fees.stt + fees.brokerage + fees.exchange + fees.gst


def test_vwap() -> None:
    vwap = PricingService.vwap([Decimal("100"), Decimal("200")], [Decimal("1"), Decimal("1")])
    assert vwap == Decimal("150")
    with pytest.raises(ValueError):
        PricingService.vwap([], [])
    with pytest.raises(ValueError):
        PricingService.vwap([Decimal("100")], [Decimal("1"), Decimal("2")])


def test_slippage_bps() -> None:
    assert PricingService.slippage_bps(Decimal("100"), Decimal("101")) == Decimal("100")
    assert PricingService.slippage_bps(Decimal("100"), Decimal("99")) == Decimal("-100")
    with pytest.raises(ValueError):
        PricingService.slippage_bps(Decimal("0"), Decimal("5"))
