"""Pure technical indicators: SMA, EMA, Wilder RSI."""

from __future__ import annotations


def sma(values: list[float], period: int) -> list[float]:
    """Trailing simple moving averages; empty when period is invalid."""
    if period <= 0 or len(values) < period:
        return []
    out: list[float] = []
    window = sum(values[:period])
    out.append(window / period)
    for i in range(period, len(values)):
        window += values[i] - values[i - period]
        out.append(window / period)
    return out


def ema(values: list[float], period: int) -> list[float]:
    """Exponentially weighted moving average, seeded with the period mean."""
    if period <= 0 or len(values) < period:
        return []
    alpha = 2.0 / (period + 1)
    seed = sum(values[:period]) / period
    out = [seed]
    prev = seed
    for value in values[period:]:
        prev = alpha * value + (1.0 - alpha) * prev
        out.append(prev)
    return out


def rsi(values: list[float], period: int = 14) -> list[float]:
    """Wilder RSI; one value per bar from index ``period`` onward."""
    if period <= 0 or len(values) <= period:
        return []

    def _rsi(avg_gain: float, avg_loss: float) -> float:
        if avg_loss == 0.0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100.0 - 100.0 / (1.0 + rs)

    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        delta = values[i] - values[i - 1]
        if delta >= 0:
            gains += delta
        else:
            losses -= delta
    avg_gain = gains / period
    avg_loss = losses / period
    out = [_rsi(avg_gain, avg_loss)]
    for i in range(period + 1, len(values)):
        delta = values[i] - values[i - 1]
        gain = delta if delta > 0 else 0.0
        loss = -delta if delta < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out.append(_rsi(avg_gain, avg_loss))
    return out


__all__ = ["ema", "rsi", "sma"]
