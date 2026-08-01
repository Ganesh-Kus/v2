"""ReplayEngine — deterministic event replay over a MessageLog (F17, D-24)."""

from __future__ import annotations

from datetime import datetime

from tradex_v3.infra.bus import EventBus
from tradex_v3.infra.message_log import MessageLog


class ReplayEngine:
    """Replays logged messages through the same bus handlers, in timestamp order.

    Determinism contract: the same log + the same range yields the same sequence
    every run (the log is never consumed/drained by replay).
    """

    def __init__(self, bus: EventBus, message_log: MessageLog) -> None:
        self._bus = bus
        self._log = message_log

    def run(self, start: datetime | None = None, end: datetime | None = None) -> int:
        count = 0
        for envelope in self._log.read(start, end):
            self._bus.publish(envelope.message)
            count += 1
        return count


__all__ = ["ReplayEngine"]
