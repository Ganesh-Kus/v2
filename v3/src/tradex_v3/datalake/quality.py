"""Datalake data-quality checks (F16)."""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import pairwise


class DataQualityEngine:
    """Gap detection over ordered timestamps (Phase-5 scope)."""

    @staticmethod
    def detect_gaps(
        timestamps: list[datetime],
        expected_delta: timedelta,
    ) -> list[tuple[datetime, datetime]]:
        ordered = sorted(timestamps)
        return [(prev, cur) for prev, cur in pairwise(ordered) if cur - prev > expected_delta]


__all__ = ["DataQualityEngine"]
