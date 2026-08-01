"""Report metrics computed from an equity curve."""

from __future__ import annotations

import math
import statistics


def sharpe(
    equity: list[float],
    risk_free: float = 0.0,
    periods_per_year: int = 252,
) -> float:
    if len(equity) < 2:
        return 0.0
    returns = [equity[i] / equity[i - 1] - 1.0 for i in range(1, len(equity))]
    if len(returns) < 2:
        return 0.0
    excess = [r - risk_free / periods_per_year for r in returns]
    vol = statistics.stdev(excess)
    if vol == 0:
        return 0.0
    return (statistics.mean(excess) / vol) * math.sqrt(periods_per_year)


def max_drawdown(equity: list[float]) -> float:
    """Peak-to-trough drawdown as a positive fraction of the running peak."""
    if not equity:
        return 0.0
    peak = equity[0]
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


__all__ = ["max_drawdown", "sharpe"]
