"""WS-B: stream subscription value object (FDS 05 §5.6, D-15)."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4

from tradex_v3.domain.instruments import Instrument


@dataclass(frozen=True, slots=True)
class StreamSubscription:
    """Handle returned by ``StreamService.subscribe_*``; used to unsubscribe."""

    kind: str
    instruments: tuple[Instrument, ...] = ()
    subscription_id: str = field(default_factory=lambda: str(uuid4()))


__all__ = ["StreamSubscription"]
