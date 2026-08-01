"""NSE trading calendar (F26, D-25): weekends + configurable Indian market holidays."""

from __future__ import annotations

from datetime import date

_NSE_HOLIDAYS = frozenset(
    {
        date(2026, 1, 26),  # Republic Day
        date(2026, 8, 15),  # Independence Day
        date(2026, 10, 2),  # Gandhi Jayanti
        date(2026, 12, 25),  # Christmas
    }
)


class NSETradingCalendar:
    def __init__(self, holidays: set[date] | None = None) -> None:
        self._holidays = holidays if holidays is not None else set(_NSE_HOLIDAYS)

    def is_trading_day(self, day: date) -> bool:
        if day.weekday() >= 5:  # Saturday=5, Sunday=6
            return False
        return day not in self._holidays


__all__ = ["NSETradingCalendar"]
