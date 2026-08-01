"""Market breadth: advance / decline counts and ratio."""

from __future__ import annotations


def advance_decline(returns: list[float]) -> tuple[int, int, float]:
    """Return (advances, declines, adv/dec ratio). Flat (0) returns are ignored."""
    advances = sum(1 for r in returns if r > 0)
    declines = sum(1 for r in returns if r < 0)
    ratio = advances / declines if declines else float("inf") if advances else 0.0
    return advances, declines, ratio


__all__ = ["advance_decline"]
