"""Broker-extension registry — broker-unique capabilities without protocol bloat.

The shared ``BrokerAdapter`` protocol only covers what every venue can do.
Features only one broker has (Dhan super orders/forever orders/EDIS, an
Upstox-only endpoint, ...) don't belong on that protocol, and shouldn't be
special-cased in application code either. Each gateway instead owns a
``BrokerExtensions`` registry; broker-unique features register themselves as
plain objects and callers look them up by type via ``gateway.extension(...)``
— mirrors legacy's ``BrokerSession.extension(ext_type)`` lookup, adapted to
v2's gateway-is-the-session shape (v2 has no separate session wrapper).

No concrete extension ships in this module — it is the seam, not a feature.
The first broker-unique capability that needs one registers a plain object
through this registry instead of widening ``BrokerAdapter`` or branching on
broker id in application code. (As of this pass: Dhan registers a 20-level
and a 200-level depth extension; Upstox registers a 20-level extension
plus a genuine 30-level extension over its distinct ``full_d30`` feed,
NSE-only — see ``BaseDepthExtension`` below.)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar

from domain.entities import MarketDepth
from domain.value_objects import InstrumentId

if TYPE_CHECKING:
    from typing import Protocol

    class _DepthStreamingAdapter(Protocol):
        def stream_depth(
            self,
            instrument_id: InstrumentId,
            *,
            on_depth: Callable[[MarketDepth], None] | None = ...,
            levels: int = ...,
        ) -> MarketDepth | None: ...

T = TypeVar("T")


class BrokerExtensions:
    """Per-gateway registry of broker-specific extension objects."""

    def __init__(self, *extensions: Any) -> None:
        self._extensions: list[Any] = list(extensions)

    def register(self, extension: Any) -> Any:
        self._extensions.append(extension)
        return extension

    def get(self, ext_type: type[T]) -> T:
        """Return the registered extension matching ``ext_type``.

        Raises
        ------
        LookupError
            If no matching extension is registered on this gateway.
        """
        for ext in self._extensions:
            if isinstance(ext, ext_type):
                return ext
        available = [type(e).__name__ for e in self._extensions] or ["none"]
        raise LookupError(f"Extension {ext_type!r} not registered. Available: {available}")

    def names(self) -> list[str]:
        return [type(e).__name__ for e in self._extensions]


@dataclass
class BaseDepthExtension:
    """Shared shape for a broker's N-level depth extension.

    Both Dhan and Upstox expose 20-level and 200-level depth the same way:
    reuse the gateway's quote-feed streaming adapter, which already carries
    ``depth.{buy,sell}`` on every packet — ``full_depth()`` here is that one
    shared delegation. Subclasses set ``_level_name``/``_broker_name`` and
    are otherwise complete.

    Usage::

        ext = gateway.extension(DhanDepth20Extension)
        ext.full_depth(instrument_id, on_depth=callback)
    """

    _level_name: ClassVar[str] = ""
    _broker_name: ClassVar[str] = ""
    _levels: ClassVar[int] = 0

    _streaming: _DepthStreamingAdapter | None = field(default=None, repr=False)

    @property
    def name(self) -> str:
        return self._level_name

    @property
    def broker(self) -> str:
        return self._broker_name

    def full_depth(
        self,
        instrument_id: InstrumentId,
        on_depth: Callable[[MarketDepth], None] | None = None,
    ) -> MarketDepth | None:
        """Subscribe to depth for *instrument_id*.

        Returns the most recently cached depth (or ``None`` until the first
        packet arrives). The *on_depth* callback fires on each depth packet.
        """
        if self._streaming is None:
            return None
        return self._streaming.stream_depth(instrument_id, on_depth=on_depth, levels=self._levels)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(broker={self._broker_name!r})"
