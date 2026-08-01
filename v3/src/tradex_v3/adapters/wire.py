"""Wire-level instrument mapping (06-instrument-identity-and-symbol-mapping.md §9).

``InstrumentRegistry`` maps canonical ``InstrumentId`` values to provider-native
keys with a deterministic, reversible string encoding, plus free-form aliases.
Collisions (two instruments sharing one key) are rejected with ``SDKError`` —
never silently overwritten.

Key tag: derived from the id by default (``EQ``/``FUT``/``OPT``); callers may
disambiguate id-ambiguous types (e.g. ``Index`` vs ``Equity``, which share the
same ``InstrumentId`` shape) by passing ``asset_class`` in the registration
meta (``EQ``/``IDX``/``FUT``/``OPT``/``CUR``/``COM``/``ETF``).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from tradex_v3.domain.errors import SDKError
from tradex_v3.domain.value_objects import InstrumentId

_TAG_BY_ASSET_CLASS = {
    "EQUITY": "EQ",
    "INDEX": "IDX",
    "FUTURE": "FUT",
    "OPTION": "OPT",
    "CURRENCY": "CUR",
    "COMMODITY": "COM",
    "ETF": "ETF",
}


def normalize_symbol(value: str) -> str:
    """Upper-case, strip whitespace, and drop common provider suffixes (-EQ/-BE)."""
    symbol = value.strip().upper()
    for suffix in ("-EQ", "-BE", "-FUT"):
        if symbol.endswith(suffix):
            symbol = symbol[: -len(suffix)]
            break
    return symbol


def normalize_exchange(value: str) -> str:
    return value.strip().upper()


@runtime_checkable
class WireAdapter(Protocol):
    """Reversible instrument mapping surface (registry is the reference impl)."""

    def instrument_key(self, instrument_id: InstrumentId) -> str: ...
    def reverse_instrument_key(self, key: str) -> InstrumentId | None: ...
    def resolve(self, name: str) -> InstrumentId | None: ...
    def register(self, instrument_id: InstrumentId, meta: dict[str, object]) -> None: ...
    def register_bulk(self, rows: list[dict[str, object]]) -> None: ...
    def add_alias(self, name: str, instrument_id: InstrumentId) -> None: ...


class InstrumentRegistry:
    """Deterministic, reversible, collision-rejecting instrument registry."""

    def __init__(self) -> None:
        self._by_key: dict[str, InstrumentId] = {}
        self._by_instrument: dict[InstrumentId, dict[str, object]] = {}
        self._aliases: dict[str, InstrumentId] = {}

    # -- canonical key encoding ------------------------------------------------

    @classmethod
    def instrument_key(cls, instrument_id: InstrumentId) -> str:
        return cls._key(instrument_id, cls._tag_from_id(instrument_id))

    @staticmethod
    def _tag_from_id(instrument_id: InstrumentId) -> str:
        if instrument_id.right == "FUT":
            return "FUT"
        if instrument_id.right in {"CE", "PE"}:
            return "OPT"
        return "EQ"

    @staticmethod
    def _key(instrument_id: InstrumentId, tag: str) -> str:
        iid = instrument_id
        suffix = ""
        if iid.expiry is not None:
            suffix += ":" + iid.expiry.strftime("%Y%m%d")
        if iid.strike is not None:
            suffix += ":" + str(int(iid.strike))
        if iid.right is not None:
            suffix += ":" + iid.right
        return f"{iid.exchange}_{tag}|{iid.underlying}{suffix}"

    def _default_key(self, instrument_id: InstrumentId, meta: dict[str, object]) -> str:
        tag = _TAG_BY_ASSET_CLASS.get(str(meta.get("asset_class", "")).upper())
        if tag is None:
            tag = self._tag_from_id(instrument_id)
        return self._key(instrument_id, tag)

    def reverse_instrument_key(self, key: str) -> InstrumentId | None:
        return self._by_key.get(key)

    def provider_key(self, instrument_id: InstrumentId) -> str | None:
        """Return the registered provider-native key for an instrument.

        ``register()`` stores native keys in metadata; this accessor keeps
        endpoint clients from reaching into registry internals.
        """
        meta = self._by_instrument.get(instrument_id)
        if meta is None:
            return None
        value = meta.get("key")
        return str(value) if value is not None else None

    def resolve(self, name: str) -> InstrumentId | None:
        stripped = name.strip()
        direct = self._by_key.get(stripped)
        if direct is not None:
            return direct
        return self._aliases.get(stripped.upper())

    # -- registration -----------------------------------------------------------

    def register(self, instrument_id: InstrumentId, meta: dict[str, object]) -> None:
        key = str(meta.get("key") or self._default_key(instrument_id, meta))
        self._put(key, instrument_id, meta)

    def register_bulk(self, rows: list[dict[str, object]]) -> None:
        """Register many rows atomically: validate all, then apply (no partial writes)."""
        prepared: list[tuple[str, InstrumentId, dict[str, object]]] = []
        for row in rows:
            symbol = normalize_symbol(str(row["symbol"]))
            exchange = normalize_exchange(str(row["exchange"]))
            # Deliberately generic id shape (exchange + symbol, right=None): the
            # row's asset_class controls the key tag; derivatives register via
            # ``register()`` with a full InstrumentId.
            iid = InstrumentId.equity(exchange, symbol)
            key = str(row.get("key") or self._default_key(iid, row))
            prepared.append((key, iid, dict(row)))
        pending: dict[str, InstrumentId] = dict(self._by_key)
        for key, iid, _meta in prepared:
            existing = pending.get(key)
            if existing is not None and existing != iid:
                raise SDKError(f"instrument key collision: {key!r}")
            pending[key] = iid
        for key, iid, meta in prepared:
            self._put(key, iid, meta)

    def add_alias(self, name: str, instrument_id: InstrumentId) -> None:
        # Aliases are free-form provider symbols; do NOT strip -EQ/-BE suffixes.
        self._aliases[name.strip().upper()] = instrument_id

    # -- internals ---------------------------------------------------------------

    def _put(self, key: str, instrument_id: InstrumentId, meta: dict[str, object]) -> None:
        existing = self._by_key.get(key)
        if existing is not None and existing != instrument_id:
            raise SDKError(
                f"instrument key collision: {key!r} maps to both {existing} and {instrument_id}"
            )
        # A provider may rotate an option's native key when its instrument
        # master is refreshed. Remove stale reverse entries before replacing
        # the canonical mapping; otherwise old keys would resolve to the same
        # instrument indefinitely and could be used for unintended requests.
        for old_key, old_instrument in list(self._by_key.items()):
            if old_instrument == instrument_id and old_key != key:
                del self._by_key[old_key]
        self._by_key[key] = instrument_id
        self._by_instrument[instrument_id] = dict(meta)


__all__ = [
    "InstrumentRegistry",
    "WireAdapter",
    "normalize_exchange",
    "normalize_symbol",
]
