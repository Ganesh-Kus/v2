"""Periodic disk snapshot of TradingCache, for crash-restart warm state.

Not wired into infrastructure.component.base.Component: nothing in the
codebase subclasses that ABC yet (LifecycleManager.register has zero
callers), so doing so here would be ceremony with no wiring benefit.
Instead this mirrors the threading.Event interval-loop already used by
plugins/brokers/common/token_lifecycle.py and master_lifecycle.py.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from uuid import UUID

from application.oms.trading_cache import TradingCache
from domain.entities import Order, Position, Quote
from domain.enums import OrderSide, OrderStatus, OrderType, TimeInForce
from domain.value_objects import (
    CorrelationId,
    InstrumentId,
    Money,
    OrderId,
    Price,
    Quantity,
    Timestamp,
)


def _default(o: object) -> object:
    """json.dumps default= hook. Mirrors infrastructure.message_log._to_json."""
    if is_dataclass(o):
        return asdict(o)
    if isinstance(o, Enum):
        return o.value
    if isinstance(o, UUID):
        return str(o)
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, datetime):
        return o.isoformat()
    if isinstance(o, date):
        return o.isoformat()
    if isinstance(o, Timestamp):
        return str(o.value)
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def _instrument_id_from_dict(d: dict) -> InstrumentId:
    return InstrumentId(
        exchange=d["exchange"],
        underlying=d["underlying"],
        expiry=date.fromisoformat(d["expiry"]) if d.get("expiry") else None,
        strike=Decimal(d["strike"]) if d.get("strike") is not None else None,
        right=d.get("right"),
        kind=d.get("kind"),
    )


def _order_from_dict(d: dict) -> Order:
    return Order(
        order_id=OrderId(value=d["order_id"]["value"]),
        instrument_id=_instrument_id_from_dict(d["instrument_id"]),
        side=OrderSide(d["side"]),
        order_type=OrderType(d["order_type"]),
        quantity=Quantity(value=Decimal(d["quantity"]["value"])),
        price=Price(value=Decimal(d["price"]["value"])) if d.get("price") else None,
        time_in_force=TimeInForce(d["time_in_force"]),
        status=OrderStatus(d["status"]),
        correlation_id=CorrelationId(value=UUID(d["correlation_id"]["value"])),
        filled_quantity=Quantity(value=Decimal(d["filled_quantity"]["value"])),
    )


def _position_from_dict(d: dict) -> Position:
    return Position(
        instrument_id=_instrument_id_from_dict(d["instrument_id"]),
        quantity=Quantity(value=Decimal(d["quantity"]["value"])),
        avg_price=Price(value=Decimal(d["avg_price"]["value"])),
        realized_pnl=Money(amount=Decimal(d["realized_pnl"]["amount"]), currency=d["realized_pnl"]["currency"]),
        unrealized_pnl=Money(amount=Decimal(d["unrealized_pnl"]["amount"]), currency=d["unrealized_pnl"]["currency"]),
    )


def _quote_from_dict(d: dict) -> Quote:
    return Quote(
        instrument_id=_instrument_id_from_dict(d["instrument_id"]),
        bid=Price(value=Decimal(d["bid"]["value"])),
        ask=Price(value=Decimal(d["ask"]["value"])),
        bid_size=Quantity(value=Decimal(d["bid_size"]["value"])),
        ask_size=Quantity(value=Decimal(d["ask_size"]["value"])),
        timestamp=datetime.fromisoformat(d["timestamp"]),
    )


class Snapshotter:
    """Periodically dumps TradingCache to JSON files under a directory.

    Each save() writes a new ``snapshot_<ts_ns>.json``; load() restores from
    the most recently written one. Old snapshot files are never pruned.
    ponytail: unbounded snapshot files; add retention/pruning if disk matters.
    """

    def __init__(self, cache: TradingCache, path: str | Path, interval_seconds: float = 60.0) -> None:
        self._cache = cache
        self._dir = Path(path)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._interval = interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def save(self) -> Path:
        out = self._dir / f"snapshot_{time.time_ns()}.json"
        out.write_text(json.dumps(self._cache.snapshot(), default=_default))
        return out

    def load(self) -> bool:
        """Restore cache from the latest snapshot file. Returns False if none exists."""
        files = sorted(self._dir.glob("snapshot_*.json"))
        if not files:
            return False
        raw = json.loads(files[-1].read_text())
        self._cache.restore(
            {
                "orders": {k: _order_from_dict(v) for k, v in raw.get("orders", {}).items()},
                "positions": {k: _position_from_dict(v) for k, v in raw.get("positions", {}).items()},
                "quotes": {k: _quote_from_dict(v) for k, v in raw.get("quotes", {}).items()},
            }
        )
        return True

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout_seconds: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_seconds)
            self._thread = None

    def _run(self) -> None:
        while not self._stop_event.wait(self._interval):
            self.save()
