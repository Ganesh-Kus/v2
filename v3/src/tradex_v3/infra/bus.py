"""EventBus — typed publish/subscribe with per-subscriber error isolation (F23, D-22).

A handler exception is reported to an injectable ``on_error`` callback and never
breaks delivery to other subscribers.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from tradex_v3.infra.message_log import MessageLog

MessageHandler = Callable[[object], None]
ErrorHandler = Callable[[BaseException], None]


class Subscription:
    """Handle returned by ``subscribe``; ``cancel()`` removes the subscriber."""

    def __init__(self, bus: EventBus, msg_type: type, handler: MessageHandler) -> None:
        self._bus = bus
        self.msg_type = msg_type
        self.handler = handler
        self.active = True

    def cancel(self) -> None:
        if self.active:
            self._bus.unsubscribe(self)


def _swallow(_exc: BaseException) -> None:
    return None


class EventBus:
    """In-process message bus. ``message_log`` is optional (F23 replay)."""

    def __init__(
        self,
        on_error: ErrorHandler | None = None,
        message_log: MessageLog | None = None,
    ) -> None:
        self._subs: list[Subscription] = []
        self._on_error: ErrorHandler = on_error or _swallow
        self._log = message_log
        self._stopped = False

    def subscribe(self, msg_type: type, handler: MessageHandler) -> Subscription:
        sub = Subscription(self, msg_type, handler)
        self._subs.append(sub)
        return sub

    def unsubscribe(self, subscription: Subscription) -> None:
        if subscription in self._subs:
            self._subs.remove(subscription)
            subscription.active = False

    def publish(self, message: object) -> None:
        if self._log is not None:
            self._log.append(message)
        self._deliver(message)

    def _deliver(self, message: object) -> None:
        """Dispatch to matching active subscribers with per-handler error isolation."""
        for sub in list(self._subs):
            if not sub.active or not isinstance(message, sub.msg_type):
                continue
            try:
                sub.handler(message)
            except Exception as exc:  # noqa: BLE001 — isolation is the contract
                self._on_error(exc)

    def stop(self) -> None:
        self._stopped = True

    def replay(self, start: datetime | None = None, end: datetime | None = None) -> None:
        """Replay logged messages through the same handlers (deterministic order).

        Delivery uses ``_deliver`` directly — replay must not append replayed
        messages back into the log it is reading from (that would both duplicate
        history and loop forever on a live in-memory log).
        """
        if self._log is None:
            return
        for envelope in self._log.read(start, end):
            self._deliver(envelope.message)

    @property
    def stopped(self) -> bool:
        return self._stopped

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"EventBus(subs={len(self._subs)}, stopped={self._stopped})"


__all__ = ["EventBus", "MessageHandler", "Subscription"]
