"""Domain port for message bus."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class MessageBusPort(Protocol):
    """Port for message bus operations."""

    def publish(self, message: object) -> None: ...

    def subscribe(self, msg_type: type, handler) -> "Subscription": ...

    def unsubscribe(self, subscription: "Subscription") -> None: ...


@runtime_checkable
class Subscription(Protocol):
    """Subscription handle."""

    def cancel(self) -> None: ...