"""Indian equity fee calculator + pricing services (F24, D-19).

Pure Decimal math, no I/O. STT/brokerage/exchange/GST rates for the equity
cash segment; all values quantized to 2dp (paisa) with ROUND_HALF_UP.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from tradex_v3.domain.enums import OrderSide

_STT_DELIVERY_SELL = Decimal("0.001")  # 0.1% on delivery sell only
_STT_INTRADAY_SELL = Decimal("0.00025")  # 0.025% on intraday sell only
_BROKERAGE_RATE = Decimal("0.0003")  # 0.03%
_BROKERAGE_CAP = Decimal(20)  # Rs 20 per order cap
_EXCHANGE_RATE = Decimal("0.0000345")  # 0.00345% NSE txn charges
_GST_RATE = Decimal("0.18")  # 18% on (brokerage + exchange)


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class FeeBreakdown:
    stt: Decimal
    brokerage: Decimal
    exchange: Decimal
    gst: Decimal

    @property
    def total(self) -> Decimal:
        return self.stt + self.brokerage + self.exchange + self.gst


class FeeCalculator:
    """STT + brokerage + exchange + GST for Indian equities."""

    @staticmethod
    def equity_delivery(
        *,
        side: OrderSide,
        price: Decimal,
        quantity: Decimal,
    ) -> FeeBreakdown:
        turnover = price * quantity
        stt = Decimal(0) if side is OrderSide.BUY else _q2(turnover * _STT_DELIVERY_SELL)
        return FeeCalculator._common(turnover, stt)

    @staticmethod
    def equity_intraday(
        *,
        side: OrderSide,
        price: Decimal,
        quantity: Decimal,
    ) -> FeeBreakdown:
        turnover = price * quantity
        stt = Decimal(0) if side is OrderSide.BUY else _q2(turnover * _STT_INTRADAY_SELL)
        return FeeCalculator._common(turnover, stt)

    @staticmethod
    def _common(turnover: Decimal, stt: Decimal) -> FeeBreakdown:
        brokerage = _q2(min(turnover * _BROKERAGE_RATE, _BROKERAGE_CAP))
        exchange = _q2(turnover * _EXCHANGE_RATE)
        gst = _q2((brokerage + exchange) * _GST_RATE)
        return FeeBreakdown(stt=stt, brokerage=brokerage, exchange=exchange, gst=gst)


class PricingService:
    """Pure calculation helpers for pricing. No I/O."""

    @staticmethod
    def vwap(prices: list[Decimal], quantities: list[Decimal]) -> Decimal:
        if len(prices) != len(quantities) or not prices:
            raise ValueError("prices and quantities must be non-empty and same length")
        total_value = sum(p * q for p, q in zip(prices, quantities, strict=True))
        total_qty = sum(quantities)
        return total_value / total_qty

    @staticmethod
    def slippage_bps(expected_price: Decimal, fill_price: Decimal) -> Decimal:
        if expected_price == Decimal(0):
            raise ValueError("expected_price must not be zero")
        diff = fill_price - expected_price
        return (diff / expected_price * Decimal(10000)).quantize(Decimal(1))


__all__ = ["FeeBreakdown", "FeeCalculator", "PricingService"]
